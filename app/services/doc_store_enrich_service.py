"""Per-document enrichment (document store phase 2, plan §3, §5, §9; ADR-193).

The worker calls `enrich_next()` when it has no reading to do, in the admin's enrichment hours.
It takes the next stored document that has no enrichment from the current prompt and model, sends
its text to the chosen [CLS] pipeline's **local** model in one request, checks the reply
(doc_store_enrichment, C1-C9) and stores the result as an encrypted doc_store_results row.

Why the model is called directly, not through PipelineEngine (plan §9, D1): a pipeline run keeps
its input, context snapshots and output as plain text in pipeline_runs, which is backed up,
outlives the text's 12-month expiry and is readable by AuditFilter. The document text must stay in
the encrypted store. So:
  - the pipeline is only the source of the settings: its prompt_assembly step's user prompt (and
    that prompt's system prompt), its inference step's model and request parameters;
  - the local-only rule is checked here before every call: the model's provider must be local, or
    nothing is sent (the same rule as InferenceNode._security_pre_check for redact_none);
  - nothing is written to pipeline_runs; the result row records the pipeline, prompt version, model,
    time taken, status and check counts.

The prompt version is a hash of everything that shapes the reply (system prompt, template, model,
temperature, output cap, request parameters), so a change in Pipeline Designer makes documents
whose text is still stored eligible again. One row per document x prompt version: a failed result
is not retried until the prompt or model changes. A model host that can't be reached writes no row:
the worker's breaker pauses enrichment instead.

Nothing is logged but ids, counts, statuses and error class names.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field

from flask import current_app

from app.services import doc_store_enrichment as checks
from app.services import doc_store_letters

KIND = 'enrichment'
CALL_TIMEOUT_S = 180            # C9: longer than the slowest expected call (~25 s at the output cap)
_TEMPLATE_VAR = '{{input.user_prompt}}'


class HostUnavailable(Exception):
    """The model host could not be reached: pause, write nothing."""


@dataclass
class EnrichConfig:
    pipeline_id: int
    user_prompt_id: int
    model_pk: int
    model_label: str
    provider_name: str
    system_prompt: str
    template: str
    temperature: float | None
    max_tokens: int
    request_params: dict = field(default_factory=dict)
    context_length: int = 0
    prompt_version: str = ''


# ── settings and configuration ────────────────────────────────────────────────

def _setting(key):
    from app.services import doc_store_settings as st
    return st.get(key)


def switched_on() -> bool:
    from app.services import doc_store_service as svc
    return svc.enabled() and bool(_setting('doc_store.enrich_enabled'))


def in_hours(now=None) -> bool:
    from app.services import doc_store_service as svc
    now = now or svc._local_now()
    t = now.hour * 60 + now.minute
    start, stop = svc._minutes(_setting('doc_store.enrich_start')), svc._minutes(_setting('doc_store.enrich_stop'))
    if start == stop:
        return True
    return start <= t < stop if start < stop else (t >= start or t < stop)


def candidate_pipelines() -> list[dict]:
    """[CLS] pipelines whose inference step names a local model: what the Setup list offers."""
    from app.models.pipeline import Pipeline, PipelineStatus
    out = []
    for p in Pipeline.query.filter(Pipeline.status != PipelineStatus.archived).order_by(Pipeline.name).all():
        if (p.classifier or '').strip().upper() != '[CLS]':
            continue
        cfg = load_config(p.id)
        out.append({'id': p.id, 'name': p.name, 'ok': isinstance(cfg, EnrichConfig),
                    'problem': '' if isinstance(cfg, EnrichConfig) else cfg})
    return out


def load_config(pipeline_id: int | None = None) -> EnrichConfig | str:
    """The settings to enrich with, or a short reason (shown in Setup) why enrichment can't run."""
    from app.extensions import db
    from app.models.ai_provider import AIModel
    from app.models.pipeline import Pipeline, PipelineStatus
    from app.models.prompt import UserPrompt
    from app.services import request_params as rp
    from app.services.pipeline.nodes.prompt_assembly import assemble_system_prompt

    pipeline_id = pipeline_id if pipeline_id is not None else _setting('doc_store.enrich_pipeline_id')
    if not pipeline_id:
        return 'no enrichment pipeline chosen'
    p = db.session.get(Pipeline, pipeline_id)
    if not p or p.status == PipelineStatus.archived:
        return 'the chosen pipeline is missing or archived'
    steps = sorted(p.steps, key=lambda s: s.step_order) if hasattr(p, 'steps') else []
    prompt_cfg = inference_cfg = None
    for s in steps:
        try:
            cfg = json.loads(s.config_json or '{}')
        except ValueError:
            cfg = {}
        if s.node_type == 'prompt_assembly' and prompt_cfg is None:
            prompt_cfg = cfg
        elif s.node_type == 'inference' and inference_cfg is None:
            inference_cfg = cfg
    if not prompt_cfg or not prompt_cfg.get('user_prompt_id'):
        return 'the pipeline has no prompt step with a user prompt'
    up = db.session.get(UserPrompt, prompt_cfg['user_prompt_id'])
    if not up or not up.is_active:
        return 'the pipeline\'s user prompt is missing or inactive'
    if _TEMPLATE_VAR not in (up.prompt_text or ''):
        return 'the user prompt has no {{input.user_prompt}} for the document text'
    model_pk = (inference_cfg or {}).get('model_id') or prompt_cfg.get('model_id') or up.default_model_id
    model = db.session.get(AIModel, model_pk) if model_pk else None
    if not model or not model.is_enabled or not model.provider or not model.provider.is_enabled:
        return 'the pipeline\'s model is missing or disabled'
    if not model.provider.is_local:
        return 'the pipeline\'s model is not local: document text is never sent to a cloud model'
    if not model.context_length:
        return 'the model has no context length set (Setup → Models)'
    system_text, _, _ = assemble_system_prompt(prompt_cfg, up)
    try:
        step_params = rp.check((inference_cfg or {}).get('request_params'), allow_null=True)
    except ValueError:
        step_params = None
    params = rp.merged(rp.load(model.request_params), step_params) or {}
    max_tokens = int(prompt_cfg.get('max_tokens') or up.max_tokens or 3000)
    temperature = prompt_cfg.get('temperature', up.temperature)
    cfg = EnrichConfig(pipeline_id=p.id, user_prompt_id=up.id, model_pk=model.id,
                       model_label=f'{model.model_id} @ {model.provider.name}'[:200],
                       provider_name=model.provider.name, system_prompt=system_text or '',
                       template=up.prompt_text, temperature=temperature, max_tokens=max_tokens,
                       request_params=params, context_length=int(model.context_length))
    if checks.text_cap(cfg.context_length, cfg.max_tokens) < 2_000:
        return 'the model\'s context length is too small for documents'
    shape = json.dumps([cfg.system_prompt, cfg.template, model.id, model.model_id, temperature,
                        max_tokens, params, checks.SCHEMA_VERSION], sort_keys=True, default=str)
    cfg.prompt_version = f'{p.id}:{hashlib.sha256(shape.encode()).hexdigest()[:16]}'
    return cfg


# ── the model call ────────────────────────────────────────────────────────────

def _call_model(cfg: EnrichConfig, user_text: str) -> tuple[str, str | None]:
    """One request to the local model. (reply text, finish reason). HostUnavailable when it can't
    be reached; other errors propagate (a failed attempt)."""
    import openai
    from app.extensions import db
    from app.models.ai_provider import AIModel
    from app.services.ai_providers.factory import get_provider
    model = db.session.get(AIModel, cfg.model_pk)
    if not model or not model.provider or not model.provider.is_local:      # checked again, every call
        raise PermissionError('enrichment model is not local')
    provider = get_provider(model.provider, model.model_id)
    if getattr(provider, 'is_cloud', True):
        raise PermissionError('enrichment provider is not local')
    try:
        res = provider.generate(prompt=user_text, system_prompt=cfg.system_prompt or None,
                                temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                                request_params=cfg.request_params or None,
                                timeout=CALL_TIMEOUT_S, max_retries=0)
    except (openai.APIConnectionError, ConnectionError) as exc:
        if isinstance(exc, openai.APITimeoutError):
            raise
        raise HostUnavailable(type(exc).__name__) from exc
    return res.content or '', res.finish_reason


# ── one document ──────────────────────────────────────────────────────────────

@dataclass
class Done:
    status: str            # a result status, 'none' (nothing to do) or 'unavailable'
    document_id: int | None = None
    run_ms: int = 0


def enrich_next(cfg: EnrichConfig, call=None, only_redo: bool = False) -> Done:
    """Enrich the next document that needs it. `call(cfg, user_text) -> (reply, finish_reason)` is
    the model call (a fake in tests). only_redo: just a document a doctor asked to have summarised
    again (ADR-210)."""
    from app.extensions import db
    from app.repositories import doc_store_repository as repo
    call = call or _call_model
    doc = repo.next_to_enrich(cfg.prompt_version, only_redo=only_redo)
    if doc is None:
        db.session.rollback()
        return Done('none')
    doc_id, content_hash, text, source = doc
    db.session.rollback()                 # no transaction is held open across the model call

    letter_cut = False
    if source == 'letter':
        # A sent letter: the doctor's part only (ADR-196). A health summary printout has none, so
        # no model is asked.
        part = doc_store_letters.body(text)
        if part.kind == 'health_summary':
            repo.save_enrichment(
                document_id=doc_id, kind=KIND, pipeline_id=cfg.pipeline_id,
                prompt_version=cfg.prompt_version, model=cfg.model_label,
                schema_version=checks.SCHEMA_VERSION, text_hash=content_hash, result=None,
                status='no_content', run_ms=0,
                checks=json.dumps({'reason': 'health_summary_printout'}))
            current_app.logger.info('doc_store enrichment: document %s no_content (health summary printout)',
                                    doc_id)
            return Done('no_content', doc_id, 0)
        text, letter_cut = part.text, part.cut

    sent, truncated = checks.cap_text(text, cfg.context_length, cfg.max_tokens)
    user_text = cfg.template.replace(_TEMPLATE_VAR, sent)   # single pass: document text is never re-templated
    t0 = time.monotonic()
    outcome, raw, error = None, None, ''
    for attempt in (1, 2):
        try:
            raw, finish = call(cfg, user_text)
        except HostUnavailable:
            raise
        except Exception as exc:            # noqa: BLE001 - timeout or model error on this document
            error = type(exc).__name__
            raw, finish = None, None
            if attempt == 1:
                continue
            outcome = checks.Outcome('failed', None, {'truncated': truncated}, reason=f'error: {error}'[:60])
            break
        outcome = checks.check(raw, sent, truncated=truncated, finish_reason=finish, final=attempt == 2)
        if not outcome.retry:
            break
    run_ms = int((time.monotonic() - t0) * 1000)

    counts = dict(outcome.checks)
    if letter_cut:
        counts['letter_body_only'] = True
    if outcome.reason:
        counts['reason'] = outcome.reason
    keep_raw = outcome.status in ('failed', 'withheld') and raw
    result = outcome.result
    repo.save_enrichment(
        document_id=doc_id, kind=KIND, pipeline_id=cfg.pipeline_id, prompt_version=cfg.prompt_version,
        model=cfg.model_label, schema_version=checks.SCHEMA_VERSION, text_hash=content_hash,
        result=json.dumps(result, ensure_ascii=False) if result is not None else None,
        clinical_score=(result or {}).get('clinical_score'),
        administrative=(result or {}).get('administrative') if result is not None else None,
        status=outcome.status, run_ms=run_ms, checks=json.dumps(counts),
        raw_reply=raw if keep_raw else None)
    current_app.logger.info('doc_store enrichment: document %s %s in %d ms', doc_id, outcome.status, run_ms)
    return Done(outcome.status, doc_id, run_ms)
