"""flask documents … — the document store (ADR-193). Output is counts only: never text, names
or document details.

  flask documents enqueue --patient-id N [--all]   queue a patient's documents (12 months, or all)
  flask documents status [--patient-id N]          queue and store counts
  flask documents run --max N                      read up to N queued documents in this process
                                                   (for checks; the worker is doc_store_worker.py)
  flask documents worker-status                    the workers' last heartbeats
"""
import json

import click
from flask import current_app
from flask.cli import AppGroup

from app.repositories import doc_store_repository as repo
from app.services import doc_store_service as svc

documents_cli = AppGroup('documents', help='The document store (ADR-193).')


def _need_enabled():
    if not svc.enabled():
        raise click.ClickException('DOCUMENT_STORE_ENABLED is off on this instance.')


@documents_cli.command('enqueue')
@click.option('--patient-id', type=int, required=True)
@click.option('--all', 'whole', is_flag=True, help='The whole history, not only 12 months.')
def enqueue(patient_id, whole):
    _need_enabled()
    n = svc.enqueue_patient(patient_id, 'all' if whole else '12m')
    click.echo(f'queued {n} document(s)')


@documents_cli.command('requeue-pages')
def requeue_pages():
    """Queue again stored scans read before every page row was read (ADR-207). The worker also
    does this when it starts."""
    _need_enabled()
    click.echo(f'queued {svc.requeue_partial_scans()} document(s)')


@documents_cli.command('status')
@click.option('--patient-id', type=int)
def status(patient_id):
    click.echo(json.dumps({'queue': repo.queue_counts(patient_id), 'store': repo.store_counts(patient_id)}))


@documents_cli.command('run')
@click.option('--max', 'max_docs', type=int, default=10, show_default=True)
def run(max_docs):
    _need_enabled()
    from app.services.doc_store_worker import Worker
    w = Worker(current_app._get_current_object())
    n = 0
    while n < max_docs and w.step():
        n += 1
    click.echo(json.dumps({'read': n, 'outcomes': dict(w.outcomes)}))


@documents_cli.command('worker-status')
def worker_status():
    from app.models.system_setting import SystemSetting
    rows = SystemSetting.query.filter(SystemSetting.key.like('doc_store.worker.%')).all()
    for r in rows:
        click.echo(f'{r.key}: {json.dumps(r.value)}')
    if not rows:
        click.echo('no worker has reported')
