"""Non-destructive first-install commands. No legacy database is read."""
import click
from flask.cli import AppGroup
from app.extensions import db

install_cli = AppGroup('install', help='Initialise a clean MedUI installation.')


@install_cli.command('defaults')
def defaults():
    """Add neutral defaults and a basic BP bundle, preserving existing settings."""
    from app.models.system_setting import SystemSetting
    from app.models.data_bundle import DataBundle, BundleBlock
    # The AI guardrails start on in this edition (upstream ADR-087..089): scope
    # instruction (practice default 'record'), request check recorded, notices.
    for key, value in {'privacy.protect_staff': True, 'data.retention_days': 180,
                       'ui.default_theme': 'light',
                       'scope.enabled': True, 'scope.default_key': 'record',
                       'scope.check_mode': 'record', 'notice.enabled': True,
                       # The criterion review (upstream ADR-109, ADR-165), a record-coding audit,
                       # starts on (0.68.0, the maintainer and clinical lead's decision: showing
                       # the information is more defensible than hiding it). A practice that
                       # switches it off (Setup → General → Patient Record) keeps its choice. The
                       # results badges are each user's own setting, on until the user unticks
                       # them (upstream ADR-166): nothing to set here.
                       'clinical.criterion_review': True}.items():
        if not SystemSetting.query.filter_by(key=key).first():
            db.session.add(SystemSetting(key=key, value=value))
    # Before 0.68.0 the criterion review was added off. A row still off with no description was
    # never saved in Setup (saving there writes one), so it is the old default, not a choice: turn
    # it on once, and mark it so it is never changed again.
    review = SystemSetting.query.filter_by(key='clinical.criterion_review').first()
    if review is not None and review.value is False and not review.description:
        review.value = True
        review.description = 'Doctor Data: Criterion Review (on by the 0.68.0 default)'
    if not DataBundle.query.filter_by(name='clinical_context').first():
        bundle = DataBundle(name='clinical_context', description='Core Best Practice clinical data; no external summariser required.')
        db.session.add(bundle)
        db.session.flush()
        for order, block in enumerate(('demographics', 'history', 'medications', 'allergies', 'immunizations')):
            db.session.add(BundleBlock(bundle_id=bundle.id, block_order=order,
                                       block_source=block, label=block.replace('_', ' ').title()))
    db.session.commit()
    click.echo('Installation defaults ready; existing settings preserved.')


def _local_admin_exists() -> bool:
    from app.models.user import User
    return User.query.filter_by(is_local_admin=True, is_active=True).first() is not None


def _prompt_unless_admin(ctx, param, value):
    # --if-missing is checked first (is_eager), so a re-run asks for nothing.
    if value is None and not (ctx.params.get('if_missing') and _local_admin_exists()):
        return click.prompt(param.name.capitalize(), hide_input=param.name == 'password',
                            confirmation_prompt=param.name == 'password')
    return value


@install_cli.command('admin')
@click.option('--if-missing', is_flag=True, is_eager=True,
              help='Do nothing if an active local administrator already exists.')
@click.option('--username', callback=_prompt_unless_admin)
@click.option('--password', callback=_prompt_unless_admin)
def admin(if_missing, username, password):
    """Create a local administrator without copying BP accounts or credentials."""
    from app.models.user import User
    if if_missing and _local_admin_exists():
        click.echo('A local administrator already exists; nothing changed.')
        return
    username = username.strip()
    if not username or username.isdigit():
        raise click.ClickException('Use a non-numeric administrator username.')
    if len(password) < 12:
        raise click.ClickException('Use a password of at least 12 characters.')
    if User.query.filter_by(username=username).first():
        raise click.ClickException('That username already exists; nothing changed.')
    user = User(username=username, display_name=username, security_level=9,
                is_local_admin=True, is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    click.echo('Local administrator created.')


@install_cli.command('seeds')
@click.option('--dry-run', is_flag=True, help='Validate and simulate all writes, then roll back.')
@click.option('--include-reference-data', is_flag=True, hidden=True,
              help='No longer needed: the reference data is always installed (0.66.0).')
def seeds(dry_run, include_reference_data):
    """Add portable prompts, draft workflows, inactive message templates, the admin lists and the drug and vaccine reference data."""
    from app.services.seed_service import install_seeds
    try:
        counts = install_seeds(dry_run=dry_run)
    except Exception as exc:
        raise click.ClickException(f'Seed installation rolled back: {exc}') from exc
    for name, result in counts.items():
        click.echo(f"{name}: {result['added']} added, {result['skipped']} existing preserved")
    if not dry_run:
        _seed_gpccmp_pipeline()
    click.echo('Dry run: all changes rolled back.' if dry_run else 'Seeds installed. Workflows remain drafts; messages inactive; starter-list drug names in use (check them in each medication form).')


def _seed_gpccmp_pipeline():
    """The two one-page care plans, GPCCMP v1 and v2: their decisions pages, prompts and workflows (new rows only,
    matched by name), as drafts with no model. An administrator chooses a model in the Pipeline Designer and makes
    one active; v1 is then in the top menu. For v2, the starter condition names, phrases and medicine information,
    all unapproved: nothing is offered or printed until the practice approves it (Admin → Practice Protocols).
    Also the Australian guidelines the protocol setup wizard cites (new rows only, matched by title) and the
    laboratory result tokens its measures use (new rows only), and the starter protocol (ADR-282) as a draft where the
    practice has no protocol of its own. The older multi-page draft's workflow is added only
    where those pages are switched on."""
    from app.config import _bool
    from app.commands.decisions import seed_gpccmp, seed_test_gpccmp
    from app.services import medicine_info
    from app.services.protocol_wizard import seed_guidelines, seed_result_tokens
    for name, seed in (('GPCCMP v1', seed_gpccmp), ('GPCCMP v2', seed_test_gpccmp)):
        made = seed()['made']
        click.echo(f'{name} (care plan): ' + (', '.join(made) + ' added (draft, no model)' if made else 'already there'))
    click.echo('Care plan medicine information: ' + (f'{len(medicine_info.DEFAULTS)} rows added, waiting for approval' if medicine_info.ensure_table()
                                                     else 'already there'))
    if _bool('GRID_CARE_PLANS_ENABLED'):      # asked for, not only on because AI is off
        from app.commands.gpccmp import seed_pipeline
        older = seed_pipeline()['made']
        click.echo('Older care plan draft: ' + (', '.join(older) + ' added (draft, no model)' if older else 'already there'))
    added, existing = seed_guidelines()
    click.echo(f'Guideline library (for Practice Protocols): {added} added, {existing} already there')
    added, left = seed_result_tokens()
    click.echo(f'Laboratory result tokens (for care plans): {added} added, {left} already set up here')
    from app.services import starter_protocol
    click.echo('Practice protocol: ' + ('the starter protocol was added as a draft, to accept section by section in Admin → Practice Protocols'
                                        if starter_protocol.seed() else 'not added (this practice has its own, or was given the starter before)'))


def _care_plan_items_to_add() -> list[str]:
    """What _seed_gpccmp_pipeline would add that the practice would notice, for the dry run an upgrade shows first."""
    from app.models.pipeline import Pipeline
    from app.services import decision_page_seed, mapping_service, medicine_info, plan_letter_seed, plan_phrases
    out = [f'workflow: {s.PIPELINE_NAME}' for s in (decision_page_seed, plan_letter_seed)
           if Pipeline.query.filter_by(name=s.PIPELINE_NAME).first() is None]
    for table, label, rows in ((plan_phrases.HANDLES, 'condition names', plan_phrases.DEFAULT_HANDLES),
                               (plan_phrases.PHRASES, 'phrases', plan_phrases.DEFAULT_PHRASES),
                               (medicine_info.TABLE, 'medicine information', medicine_info.DEFAULTS)):
        if not mapping_service.get_table(table):
            out.append(f'care plan wording: {label}, {len(rows)} rows')
    from app.services import starter_protocol
    if starter_protocol.wanted():
        out.append('practice protocol: the starter protocol, as a draft for the practice to read and approve')
    return out


_RESYNC_HEADINGS = (
    ('updated', 'Updated to this release'),
    ('replaced', 'Replaced although edited here (--replace)'),
    ('added', 'Added (new in this release)'),
    ('filled', 'Given settings new in this release (only where none was chosen)'),
    ('approved', 'Starter-list drug names now in use (unchanged since seeded)'),
    ('customised', 'Edited here, left alone (to take the release version: --replace "<name>")'),
    ('dropped-archived', 'Dropped from this release, archived'),
    ('dropped', 'Dropped from this release, still here (archive with --archive-dropped)'),
    ('dropped-in-use', 'Dropped from this release, kept because something in use relies on it'),
    ('dropped-customised', 'Dropped from this release, edited here, left alone'),
    ('skipped', 'Skipped'),
)


@install_cli.command('resync-seeds')
@click.option('--dry-run', is_flag=True, help='List what would change, then roll back.')
@click.option('--archive-dropped', is_flag=True,
              help='Archive seeded items this release has dropped (never deletes).')
@click.option('--replace', multiple=True, metavar='NAME',
              help='Take the release version of a seeded item even though it was edited here. Repeatable.')
def resync_seeds(dry_run, archive_dropped, replace):
    """Bring seeded prompts and workflows up to this release after an upgrade.

    Updates only items still exactly as a release seeded them; keeps each workflow's
    model, data bundle and status; never touches items the practice created. Replaced
    text is kept as an earlier version. Back up the database first.
    """
    from app.services.seed_resync_service import resync_seeds as run
    try:
        report = run(dry_run=dry_run, archive_dropped=archive_dropped, replace=replace)
    except Exception as exc:
        raise click.ClickException(f'Seed resync rolled back: {exc}') from exc
    labels = {'system_prompts': 'system prompt', 'user_prompts': 'prompt', 'pipelines': 'workflow',
              'data_bundles': 'data bundle', 'message_templates': 'message template',
              'admin_lists': 'admin list', 'reference': 'reference data'}
    current = sum(1 for r in report if r['outcome'] == 'current')
    click.echo(f'Already up to date: {current}')
    for outcome, heading in _RESYNC_HEADINGS:
        rows = [r for r in report if r['outcome'] == outcome]
        if not rows:
            continue
        click.echo(f'\n{heading} ({len(rows)}):')
        for r in rows:
            detail = f" — {r['note']}" if r['note'] else ''
            click.echo(f"  {labels.get(r['category'], r['category'])}: {r['name']}{detail}")
    if dry_run:
        new = _care_plan_items_to_add()
        if new:
            click.echo('\nCare plans: would be added (workflows switched off, wording and protocol unapproved):')
            for n in new:
                click.echo(f'  {n}')
    else:
        _seed_gpccmp_pipeline()
    click.echo('\nDry run: all changes rolled back.' if dry_run else
               '\nResync complete. Workflow models, data bundles and status were kept.')
