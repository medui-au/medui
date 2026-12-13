"""DataAssemblyNode — sole authority on context.is_redacted and context.is_hcp_redacted.

config keys:
  bundle_name: str | None   — name of DataBundle (default 'deid_context')
  blocks: list[str] | None  — override: specific block names instead of a bundle
  user_id: int | None       — passed through to PatientJsonService for scribe blocks
  source: 'bundle' | 'none' — 'none' gathers no patient data (a [SUM] run reads only its
                              document); the redaction flag then comes from the identifiers alone
  searched_context: 'off' | 'allowed' | 'always' (ADR-215)
                            — File Search context in place of the bundle: never; when the run's
                              input carries a search spec (input.search); or always
  search_style, search_budget — the workflow's defaults for a search spec (passages/whole;
                              5000/10000/20000, or 'none' for the model's limit)
"""

import json

from flask import current_app

from app.models.pipeline import RedactionPolicy
from app.services.pipeline.context import WorkflowContext
from app.services.pipeline.node import PipelineNode


class DataAssemblyNode(PipelineNode):
    node_type = 'data_assembly'

    def __init__(self, vault=None):
        # vault is injected by the engine so it can merge token_map afterwards
        self._vault = vault

    def execute(self, context: WorkflowContext, config: dict) -> WorkflowContext:
        patient_id = context.patient_id
        policy = RedactionPolicy(context.redaction_policy)
        user_id = config.get('user_id')

        if patient_id is None:
            context.log('DataAssemblyNode', 'No patient_id; skipping data fetch')
            return context

        # ── Searched context (ADR-215) or no data at all ───────────────────────
        mode = config.get('searched_context') or 'off'
        spec_raw = (context.input or {}).get('search')
        if spec_raw is not None and mode == 'off':
            raise ValueError('This workflow does not use searched context. Choose a workflow '
                                  'that allows it, or untick Searched Context.')
        if mode == 'always' or (mode == 'allowed' and spec_raw is not None):
            return self._searched(context, config, spec_raw, policy)
        if config.get('source') == 'none':
            return self._no_data(context, policy)

        # ── Fetch data ────────────────────────────────────────────────────────
        from app.services.patient_json_service import PatientJsonService

        if not current_app.config.get('BPSDB_URI'):
            context.log('DataAssemblyNode', 'No BPSDB_URI configured; data empty')
            return context

        svc = PatientJsonService()  # auto-creates BPSDB session from config
        # The document store's full-text budget, from the run's model context (ADR-193).
        from app.services.doc_store_bundle import budget_tokens
        doc_budget = budget_tokens(context.metadata.get('context_tokens'))

        blocks_override = config.get('blocks')
        if blocks_override:
            import datetime as _dt
            raw_data: list[dict] = [{"Today's Date": _dt.datetime.now().strftime('%Y-%m-%d')}]
            for block in blocks_override:
                try:
                    val = svc.get_atomic_block(block, patient_id, deidentify=False,
                                               user_id=user_id, doc_budget=doc_budget,
                                               run_meta=context.metadata)
                    raw_data.append({block: val})
                except Exception as exc:
                    if block == 'decisions':     # never run without them (ADR-224)
                        raise
                    current_app.logger.warning('DataAssemblyNode block=%s error=%s', block, exc)
        else:
            bundle_name = config.get('bundle_name', 'deid_context')
            raw_data = svc.get_bundle(bundle_name, patient_id, deidentify=False,
                                      doc_budget=doc_budget, run_meta=context.metadata)

        context.log('DataAssemblyNode', f'Fetched {len(raw_data)} data blocks')

        # ── Apply redaction ───────────────────────────────────────────────────
        # A literal \\n, \\t or \\r in the data counts as a word boundary while the
        # passes run; the escapes are put back after (ADR-116).
        from bps_redaction.escapes import mask, unmask
        if policy != RedactionPolicy.redact_none:
            raw_data = mask(raw_data)

        if policy == RedactionPolicy.redact_all:
            from app.services.redaction_service import RedactionService
            from app.services.hcp_redaction_service import HCPRedactionService

            redacted, identifiers, hcp_map = redact_all(raw_data, patient_id, self._vault)

            # Only claim redaction if identifiers actually loaded ([] on BPSDB failure)
            context.is_redacted = bool(identifiers)
            context.is_hcp_redacted = True
            context.token_map = self._vault.get_reverse_map()
            context.log('DataAssemblyNode',
                        f'redact_all: {len(identifiers)} patient identifiers, '
                        f'{len(hcp_map)} HCP contacts redacted')
            context.data = {'blocks': unmask(redacted)}

        elif policy == RedactionPolicy.redact_pii_only:
            from app.services.redaction_service import RedactionService

            identifiers = RedactionService.get_identifiers(patient_id)
            redacted = RedactionService.redact(
                RedactionService.drop_record_numbers(raw_data), identifiers, self._vault,
                patterns=RedactionService.get_identifier_patterns(patient_id))
            redacted = RedactionService.redact_street_names(redacted, patient_id)  # ADR-033

            context.is_redacted = bool(identifiers)
            context.is_hcp_redacted = False
            context.token_map = self._vault.get_reverse_map()
            context.log('DataAssemblyNode',
                        f'redact_pii_only: {len(identifiers)} patient identifiers redacted')
            context.data = {'blocks': unmask(redacted)}

        else:  # redact_none
            context.is_redacted = False
            context.is_hcp_redacted = False
            context.log('DataAssemblyNode', 'redact_none: data assembled without redaction')
            context.data = {'blocks': raw_data}

        # Expose individual blocks by name for {{data.block_name}} template refs.
        # Handles both the bundle path (label keys) and blocks_override path
        # (block name keys).  Builds the label→name map once per call.
        _expose_named_blocks(context.data)

        return context


    # ── Searched context (ADR-215) ───────────────────────────────────────────

    def _redactor(self, policy, patient_id: int, seen: dict):
        """redact_fn for File Search's run builder: this run's policy and vault. seen['ids']
        records whether the patient's identifiers loaded (only then is the data redacted)."""
        from bps_redaction.escapes import mask, unmask

        def fn(data):
            if policy == RedactionPolicy.redact_all:
                red, identifiers, _ = redact_all(mask(data), patient_id, self._vault)
            elif policy == RedactionPolicy.redact_pii_only:
                from app.services.redaction_service import RedactionService
                identifiers = RedactionService.get_identifiers(patient_id)
                red = RedactionService.redact(
                    RedactionService.drop_record_numbers(mask(data)), identifiers, self._vault,
                    patterns=RedactionService.get_identifier_patterns(patient_id))
                red = RedactionService.redact_street_names(red, patient_id)
            else:
                return data
            seen['ids'] = seen.get('ids', True) and bool(identifiers)
            return unmask(red)
        return fn

    def _searched(self, context, config, spec_raw, policy):
        from app.services.file_search import context as fs_context
        if not current_app.config.get('BPSDB_URI'):
            context.log('DataAssemblyNode', 'No BPSDB_URI configured; data empty')
            return context
        defaults = {'style': config.get('search_style'), 'budget': config.get('search_budget')}
        try:
            spec = fs_context.clean_spec(spec_raw, defaults)
        except fs_context.SpecError as exc:
            raise ValueError(str(exc)) from exc
        seen: dict = {}
        try:
            built = fs_context.build_for_run(context.patient_id, spec,
                                             context.metadata.get('context_tokens'),
                                             self._redactor(policy, context.patient_id, seen))
        except fs_context.SpecError as exc:          # e.g. nothing found: stop before anything is sent
            raise ValueError(str(exc)) from exc
        if policy == RedactionPolicy.redact_all:
            context.is_redacted = bool(seen.get('ids'))
            context.is_hcp_redacted = True
            context.token_map = self._vault.get_reverse_map()
        elif policy == RedactionPolicy.redact_pii_only:
            context.is_redacted = bool(seen.get('ids'))
            context.is_hcp_redacted = False
            context.token_map = self._vault.get_reverse_map()
        else:
            context.is_redacted = False
            context.is_hcp_redacted = False
        text = json.dumps(built.doc, ensure_ascii=False, indent=1, default=str)
        context.data = {'blocks': [{'File Search': built.doc}], 'file_search': text}
        context.metadata['search'] = {
            'style': spec['style'], 'budget': built.budget, 'included': built.included,
            'total': built.total, 'results': built.results, 'search_ms': built.search_ms,
            'build_ms': built.build_ms, 'redact_calls': built.redact_calls,
            'terms_ignored': built.terms_ignored,
            'tokens': fs_context.tokens(fs_context.dumps(built.doc))}
        context.log('DataAssemblyNode',
                    f'searched context ({policy.value}): {built.included} of {built.total} best '
                    f'matches in a {built.budget}-token budget, {built.redact_calls} redaction '
                    f'passes, search {built.search_ms} ms, build {built.build_ms} ms'
                    + (f'; {built.terms_ignored} terms past the limit not searched'
                       if built.terms_ignored else ''))
        return context

    def _no_data(self, context, policy):
        """No patient data (source 'none'). The flag still says whether the patient's identifiers
        loaded, as the security pre-check and Inference's second pass need them."""
        context.data = {'blocks': []}
        if policy == RedactionPolicy.redact_none:
            context.is_redacted = context.is_hcp_redacted = False
        else:
            from app.services.redaction_service import RedactionService
            context.is_redacted = bool(RedactionService.get_identifiers(context.patient_id))
            context.is_hcp_redacted = policy == RedactionPolicy.redact_all
        context.log('DataAssemblyNode', 'source none: no patient data gathered')
        return context


def redact_all(data, patient_id: int, vault):
    """The redact_all passes over a patient's data (any nesting of dicts, lists and text), in order.
    Expects text masked with bps_redaction.escapes.mask (ADR-116); the caller unmasks.
    Returns (redacted, identifiers, hcp_map): identifiers is [] when BP couldn't be read, and a
    caller must not then claim the data is redacted. The pipeline's DataAssemblyNode and File
    Search's AI context (ADR-213) both use it, so the two can't drift apart."""
    from app.services.redaction_service import RedactionService
    from app.services.hcp_redaction_service import HCPRedactionService

    identifiers = RedactionService.get_identifiers(patient_id)
    # The patient's BP record number rides on every data row and the
    # model never needs it (ADR-031).
    redacted = RedactionService.drop_record_numbers(data)
    # Share links and private-network links first, whole — before a
    # name inside one becomes a token and splits it (ADR-043).
    redacted = RedactionService.redact_links(redacted)
    # Another service's identifier by its label — UR, accession
    # number — before the number-shaped passes see it (ADR-076).
    redacted = RedactionService.redact_identifier_labels(redacted)
    # The practice's own name, before a town in it is taken as a patient's
    # suburb or a contact's surname (ADR-121).
    redacted = RedactionService.redact_practice_name(redacted, vault)
    redacted = RedactionService.redact(
        redacted, identifiers, vault,
        patterns=RedactionService.get_identifier_patterns(patient_id))

    hcp_map = HCPRedactionService.build_hcp_map(patient_id)
    redacted = HCPRedactionService.redact_hcp(redacted, hcp_map, vault)

    # The practice's own sites: address, phone, fax, email. Distinct
    # tokens ([Redacted Practice: PR-…]) so a reader can tell whose
    # identifier was removed.
    practice = RedactionService.get_practice_identifiers()
    if practice:
        redacted = RedactionService.redact(redacted, practice, vault,
                                           mint=vault.mint_practice)

    # The patient's street name left without its number — only now, so a
    # full address is already a reversible token and a practice on the
    # same street keeps its own (ADR-033).
    # With the practice's suburb and postcode, in order (ADR-066, ADR-067).
    redacted = RedactionService.redact_street_names(redacted, patient_id, vault)

    # Anyone else's address — a clinician's rooms, a pathology site — and
    # the patient's former ones (ADR-035).
    redacted = RedactionService.redact_other_addresses(redacted)

    # Anyone else's date of birth, by its label (ADR-047).
    redacted = RedactionService.redact_other_dobs(redacted)

    # Email addresses and phone numbers left over after the patient's
    # and the practice's own: someone else's — a relative, a carer,
    # another clinician's rooms.
    redacted = RedactionService.redact_unlinked_contacts(redacted, vault)

    # Recurring strings on the admin always-redact list — a curated list
    # is more specific than the titled-name shape, so it goes first and a
    # listed person keeps the label given to them (ADR-030).
    redacted = RedactionService.redact_always_list(redacted, vault)

    # Whoever sits in the recipient slot of BP's letter lines — a
    # patient's shortened name, a relative, an outside specialist (ADR-032).
    redacted = RedactionService.redact_letter_recipients(redacted, vault)

    # A person named as a document's Author — an outside clinician the
    # address book does not hold (ADR-038).
    redacted = RedactionService.redact_author_slots(redacted, vault)

    # Anyone titled whom the passes above did not identify — a
    # misspelled contact, or a practitioner from another practice.
    redacted = RedactionService.redact_titled_names(redacted, vault)

    # Last: the shortened names most patients with this name go by
    # (ADR-048). After the Author and titled-name passes, so "Dr Tilly
    # Smith" is taken whole rather than leaving "Smith" (ADR-056).
    redacted = RedactionService.redact_practice_nicknames(redacted, patient_id, vault)

    # Last of all: the practice's common first names, and a surname after
    # one — carers and relatives no record names (ADR-058).
    redacted = RedactionService.redact_common_first_names(redacted, vault)
    return redacted, identifiers, hcp_map


def _expose_named_blocks(data: dict) -> None:
    """Populate data[block_name] for every block in data['blocks'].

    Allows {{data.atomic_rollup}}, {{data.demographics}}, etc. in prompt
    templates alongside the existing {{data.blocks}} aggregate reference.
    """
    from app.services.patient_json_service import BLOCK_LABELS, BLOCK_META

    block_names = set(BLOCK_META.keys())
    label_to_name = {label: name for name, label in BLOCK_LABELS.items()}

    for block_dict in data.get('blocks', []):
        if not isinstance(block_dict, dict):
            continue
        for key, value in block_dict.items():
            if key in block_names:
                data[key] = value                      # blocks_override path
            elif key in label_to_name:
                data[label_to_name[key]] = value       # bundle path
