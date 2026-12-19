"""flask decisions seed-gpccmp: add the one-page GPCCMP workflow (ADR-224). New rows only."""
import json

import click
from flask.cli import AppGroup

decisions_cli = AppGroup('decisions', help='The Decisions step (ADR-224).')


def seed_gpccmp(model_id: int | None = None) -> dict:
    from app.services import decision_page_seed as seed
    return _seed(seed, model_id, 'gpccmp_plan', 'ADR-224',
                 'You affirm the targets and what was agreed on one page; the AI words the plan (ADR-224).')


def seed_test_gpccmp(model_id: int | None = None) -> dict:
    """The trial plan written round the practice's own sentences (ADR-240), and its two tables."""
    from app.services import plan_phrases, plan_letter_seed as seed
    tables = plan_phrases.ensure_tables()
    out = _seed(seed, model_id, seed.LAYOUT, 'ADR-240',
                'You tick the practice\'s sentences; the AI writes the text around them (ADR-240).', topnav=False)
    return {**out, 'made': [f'table {t}' for t in tables] + out['made']}


def _seed(seed, model_id, layout: str, adr: str, about: str, topnav: bool = True) -> dict:
    """The page, prompts and workflow a seed module describes: new rows only, matched by name."""
    from app.extensions import db
    from app.models.ai_provider import AIModel
    from app.models.decisions import DecisionPage
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep, RedactionPolicy
    from app.models.prompt import SystemPrompt, UserPrompt
    from app.services.decision_page_service import _now, check_definition

    if model_id is not None and not db.session.get(AIModel, model_id):
        raise click.ClickException(f'No AI model with id {model_id}.')
    made = []
    if DecisionPage.query.filter_by(key=seed.PAGE_KEY).first() is None:
        problems = check_definition(seed.PAGE)
        if problems:
            raise click.ClickException(' '.join(problems))
        db.session.add(DecisionPage(key=seed.PAGE_KEY, version=1, title=seed.PAGE['title'], status='approved',
                                    definition=seed.PAGE, approved_at=_now(), change_note=f'First version ({adr})'))
        made.append('decisions page')
    if SystemPrompt.query.filter_by(name=seed.SYSTEM_PROMPT_NAME).first() is None:
        db.session.add(SystemPrompt(name=seed.SYSTEM_PROMPT_NAME, prompt_text=seed.SYSTEM_PROMPT, is_active=True,
                                    is_default=False, description=f'Words a GPCCMP from the decisions page only ({adr}).'))
        made.append('system prompt')
    up = UserPrompt.query.filter_by(name=seed.USER_PROMPT_NAME).first()
    if up is None:
        up = UserPrompt(name=seed.USER_PROMPT_NAME, prompt_text=seed.USER_PROMPT, system_prompt_name=seed.SYSTEM_PROMPT_NAME,
                        description=f'Carries the decisions page only; nothing else from the record ({adr}).',
                        show_in_assistant=False, temperature=0.2, is_active=True)
        db.session.add(up)
        db.session.flush()
        made.append('user prompt')
    pl = Pipeline.query.filter_by(name=seed.PIPELINE_NAME).first()
    if pl is None:
        pl = Pipeline(name=seed.PIPELINE_NAME, redaction_policy=RedactionPolicy.redact_all, classifier='[AI_PANEL]',
                      show_in_topnav=topnav,      # listed there once it is active
                      status=PipelineStatus.active if model_id else PipelineStatus.draft,
                      description=about)
        db.session.add(pl)
        db.session.flush()
        steps = [('decisions', {'page_key': seed.PAGE_KEY}, 'Doctor\'s decisions'),
                 ('data_assembly', {'blocks': ['decisions']}, 'Decisions only'),
                 ('prompt_assembly', {'user_prompt_id': up.id}, 'Plan prompt'),
                 ('inference', {'model_id': model_id} if model_id else {}, 'Word the plan'),
                 ('deredaction', {}, 'Restore'),
                 ('compose', {'layout': layout}, 'Lay out the plan')]
        for i, (node, cfg, label) in enumerate(steps):
            db.session.add(PipelineStep(pipeline_id=pl.id, step_order=i, node_type=node, config_json=json.dumps(cfg), label=label))
        made.append('workflow')
    db.session.commit()
    return {'made': made, 'pipeline_id': pl.id}


@decisions_cli.command('seed-gpccmp')
@click.option('--model-id', type=int, default=None, help='The AI model (otherwise set it in the Pipeline Designer).')
def seed_gpccmp_command(model_id):
    """Add the one-page GPCCMP page, prompts and workflow (new rows only)."""
    out = seed_gpccmp(model_id)
    click.echo(f"Added: {', '.join(out['made']) or 'nothing (already there)'}. Workflow id {out['pipeline_id']}.")
    if not model_id:
        click.echo('Choose its model in Admin → Pipeline Designer and set it active.')


@decisions_cli.command('seed-test-gpccmp')
@click.option('--model-id', type=int, default=None, help='The AI model (otherwise set it in the Pipeline Designer).')
def seed_test_gpccmp_command(model_id):
    """Add the GPCCMP v2 page, prompts and workflow, and the handle and phrase tables (new rows only)."""
    out = seed_test_gpccmp(model_id)
    click.echo(f"Added: {', '.join(out['made']) or 'nothing (already there)'}. Workflow id {out['pipeline_id']}.")
    if not model_id:
        click.echo('Choose its model in Admin → Pipeline Designer and set it active.')


@decisions_cli.command('add-plan-phrases')
def add_plan_phrases_command():
    """Add the starter care plan handles and phrases that the two tables don't have yet (new rows only)."""
    from app.services import plan_phrases
    plan_phrases.ensure_tables()
    added = plan_phrases.add_missing_rows()
    click.echo(f"Added {added[plan_phrases.HANDLES]} handles and {added[plan_phrases.PHRASES]} phrases.")
    for p in plan_phrases.load()[2]:
        click.echo(p)


@decisions_cli.command('seed-medicine-info')
def seed_medicine_info_command():
    """Add the medicine information table for care plans, with draft rows that print only once approved."""
    from app.services import medicine_info
    made = medicine_info.ensure_table()
    click.echo(f'Added {len(medicine_info.DEFAULTS)} draft rows. Approve them in Admin → Practice Protocols → Medicines.' if made
               else 'Already there: nothing changed.')


@decisions_cli.command('add-medicine-info')
def add_medicine_info_command():
    """Add the starter medicines the table doesn't have yet (unapproved), and more brand names for those it has."""
    from app.services import medicine_info
    medicine_info.ensure_table()
    rows, names = medicine_info.add_missing()
    click.echo(f'Added {rows} draft rows and {names} brand names. Approve them in Admin → Practice Protocols → Medicines.')


def scribe_copies() -> list[str]:
    """Copies of the active scribe workflows that can see whether a care plan was prepared: the same
    data bundle plus 'care_plan_prep', and one more paragraph in the system prompt. The originals aren't changed."""
    from app.extensions import db
    from app.models.pipeline import Pipeline, PipelineStatus, PipelineStep
    from app.models.prompt import SystemPrompt, UserPrompt
    from app.services import decision_page_seed as seed
    from app.services.pipeline.nodes.prompt_assembly import resolve_system_prompt

    tail, made = ' + care plan prep', []
    for pl in Pipeline.query.filter_by(status=PipelineStatus.active, classifier='[SCRIBE]').order_by(Pipeline.id).all():
        name = pl.name + tail
        if pl.name.endswith(tail) or Pipeline.query.filter_by(name=name).first():
            continue
        new = Pipeline(name=name, description=pl.description, redaction_policy=pl.redaction_policy,
                       classifier=pl.classifier, status=pl.status)
        db.session.add(new)
        db.session.flush()
        for s in list(pl.steps):
            cfg = json.loads(s.config_json or '{}')
            if s.node_type == 'data_assembly':
                if cfg.get('blocks'):
                    cfg['blocks'] = cfg['blocks'] + ['care_plan_prep']
                else:
                    cfg['bundle_name'] = _bundle_copy(cfg.get('bundle_name') or 'deid_context', tail)
            elif s.node_type == 'prompt_assembly':
                sp = resolve_system_prompt(cfg, db.session.get(UserPrompt, cfg['user_prompt_id']))
                cfg['system_prompt_name'] = (sp.name if sp else 'Scribe') + tail
                if SystemPrompt.query.filter_by(name=cfg['system_prompt_name']).first() is None:
                    db.session.add(SystemPrompt(name=cfg['system_prompt_name'], is_active=True, is_default=False,
                                                prompt_text=((sp.prompt_text if sp else '') + '\n\n' + seed.SCRIBE_LINE).strip(),
                                                description='A copy with the care plan preparation line (ADR-224).'))
            db.session.add(PipelineStep(pipeline_id=new.id, step_order=s.step_order, node_type=s.node_type,
                                        config_json=json.dumps(cfg), label=s.label))
        made.append(name)
    db.session.commit()
    return made


def _bundle_copy(source: str, tail: str) -> str:
    from app.extensions import db
    from app.models.data_bundle import BundleBlock, DataBundle
    name = source + tail
    if DataBundle.query.filter_by(name=name).first() is None:
        src = DataBundle.query.filter_by(name=source, is_active=True).first()
        if src is None:
            raise click.ClickException(f'No data bundle called {source}.')
        new = DataBundle(name=name, description=src.description, is_active=True)
        db.session.add(new)
        db.session.flush()
        n = 0
        for b in src.blocks:
            n = max(n, b.block_order + 1)
            db.session.add(BundleBlock(bundle_id=new.id, block_order=b.block_order, block_source=b.block_source,
                                       label=b.label, config_json=b.config_json))
        db.session.add(BundleBlock(bundle_id=new.id, block_order=n, block_source='care_plan_prep',
                                   label='Care plan preparation', config_json='{}'))
    return name


@decisions_cli.command('scribe-copies')
def scribe_copies_command():
    """Add copies of the active scribe workflows that read the care plan preparation block."""
    made = scribe_copies()
    click.echo('Added: ' + (', '.join(made) if made else 'nothing (already there)'))
