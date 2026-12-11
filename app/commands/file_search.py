"""flask file-search seed-workflow — add the Search question prompts and workflow (ADR-215), and
with --timeline the Timeline request and workflow (ADR-219).

Adds new rows only, matched by name, so running it again changes nothing. It never reads, edits,
renames or deactivates an existing prompt or workflow.
"""
import json

import click
from flask.cli import AppGroup

file_search_cli = AppGroup('file-search', help='File Search as AI context (ADR-215).')


def seed_workflow(model_id: int | None = None, timeline: bool = False) -> dict:
    from app.extensions import db
    from app.models.ai_provider import AIModel
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep, RedactionPolicy
    from app.models.prompt import SystemPrompt, UserPrompt
    from app.services.file_search import prompt_seed as seed

    if model_id is not None and not db.session.get(AIModel, model_id):
        raise click.ClickException(f'No AI model with id {model_id}.')
    made = []
    sp = SystemPrompt.query.filter_by(name=seed.SYSTEM_PROMPT_NAME).first()
    if sp is None:
        sp = SystemPrompt(name=seed.SYSTEM_PROMPT_NAME, prompt_text=seed.SYSTEM_PROMPT,
                          is_active=True, is_default=False,
                          description='How a File Search context document is made (ADR-215).')
        db.session.add(sp)
        made.append('system prompt')
    up = UserPrompt.query.filter_by(name=seed.USER_PROMPT_NAME).first()
    if up is None:
        up = UserPrompt(name=seed.USER_PROMPT_NAME, prompt_text=seed.USER_PROMPT,
                        system_prompt_name=seed.SYSTEM_PROMPT_NAME, classifier=seed.CLASSIFIER,
                        description='The doctor\'s question about a File Search (ADR-215).',
                        show_in_assistant=False, temperature=0.2, is_active=True)
        db.session.add(up)
        db.session.flush()
        made.append('user prompt')
    pl = Pipeline.query.filter_by(name=seed.PIPELINE_NAME).first()
    if pl is None:
        pl = Pipeline(name=seed.PIPELINE_NAME, redaction_policy=RedactionPolicy.redact_all,
                      status=PipelineStatus.active, classifier=seed.CLASSIFIER, is_default=False,
                      description=seed.DESCRIPTION, show_in_topnav=False)
        db.session.add(pl)
        db.session.flush()
        steps = [('data_assembly', {'searched_context': 'always'}, 'Searched context'),
                 ('prompt_assembly', {'user_prompt_id': up.id}, 'Search question'),
                 ('inference', {'model_id': model_id} if model_id else {}, 'Answer'),
                 ('deredaction', {}, 'Restore')]
        for i, (node, cfg, label) in enumerate(steps):
            db.session.add(PipelineStep(pipeline_id=pl.id, step_order=i, node_type=node,
                                        config_json=json.dumps(cfg), label=label))
        made.append('workflow')
    out = {'made': made, 'pipeline_id': pl.id, 'user_prompt_id': up.id}
    if timeline:
        out['timeline_id'] = _seed_timeline(made)
    db.session.commit()
    return out


def _seed_timeline(made: list) -> int:
    """The [TL] Timeline request and workflow, new rows only. No model is set (the clinical lead,
    2026-12-11): a seeded model id breaks when that model is deleted; the practice sets it."""
    from app.extensions import db
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep, RedactionPolicy
    from app.models.prompt import UserPrompt
    from app.services.file_search import prompt_seed as seed

    up = UserPrompt.query.filter_by(name=seed.TL_USER_PROMPT_NAME).first()
    if up is None:
        up = UserPrompt(name=seed.TL_USER_PROMPT_NAME, prompt_text=seed.TL_USER_PROMPT,
                        system_prompt_name=seed.SYSTEM_PROMPT_NAME, classifier=seed.TL_CLASSIFIER,
                        description='A dated list of what is recorded about a topic (ADR-219).',
                        show_in_assistant=False, temperature=0.2, is_active=True)
        db.session.add(up)
        db.session.flush()
        made.append('timeline request')
    pl = Pipeline.query.filter_by(name=seed.TL_PIPELINE_NAME).first()
    if pl is None:
        pl = Pipeline(name=seed.TL_PIPELINE_NAME, redaction_policy=RedactionPolicy.redact_all,
                      status=PipelineStatus.active, classifier=seed.TL_CLASSIFIER, is_default=False,
                      description=seed.TL_DESCRIPTION, show_in_topnav=False)
        db.session.add(pl)
        db.session.flush()
        steps = [('data_assembly', {'searched_context': 'always', 'search_style': 'passages',
                                    'search_budget': '20000'}, 'Searched context'),
                 ('prompt_assembly', {'user_prompt_id': up.id}, 'Timeline'),
                 ('inference', {}, 'Answer'),
                 ('deredaction', {}, 'Restore')]
        for i, (node, cfg, label) in enumerate(steps):
            db.session.add(PipelineStep(pipeline_id=pl.id, step_order=i, node_type=node,
                                        config_json=json.dumps(cfg), label=label))
        made.append('timeline workflow')
    return pl.id


@file_search_cli.command('seed-workflow')
@click.option('--model-id', type=int, default=None,
              help='The AI model for Search question (otherwise the default model).')
@click.option('--timeline', is_flag=True, default=False,
              help='Also add the Timeline request and workflow (ADR-219); its model is set by hand.')
def seed_workflow_command(model_id, timeline):
    """Add the Search question prompts and workflow, and with --timeline the Timeline ones
    (new rows only)."""
    out = seed_workflow(model_id, timeline=timeline)
    click.echo(f"Added: {', '.join(out['made']) or 'nothing (already there)'}. "
               f"Workflow id {out['pipeline_id']}"
               + (f", Timeline workflow id {out['timeline_id']}" if timeline else '') + '.')
