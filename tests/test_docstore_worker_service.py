"""The document store's reader as the compose service `worker` (medui_os 0.63.0).

It exists only while DOCUMENT_STORE_ENABLED=true (./medui.sh features creates and removes it, as
for OCR), runs the app's own image, and is stopped and started around an upgrade's migrations.
"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _compose():
    return yaml.safe_load((ROOT / 'compose.yaml').read_text())


def test_worker_runs_the_apps_image_only_in_its_own_profile():
    w = _compose()['services']['worker']
    assert w['profiles'] == ['docstore']
    assert w['image'] == '${COMPOSE_PROJECT_NAME:-medui_os}-app:latest' and w['pull_policy'] == 'never'
    assert 'build' not in w and 'ports' not in w
    assert w['command'] == ['python', 'doc_store_worker.py']
    assert w['env_file'] == _compose()['services']['app']['env_file']
    assert w['environment']['DATABASE_URL'] == _compose()['services']['app']['environment']['DATABASE_URL']
    assert w['depends_on']['db']['condition'] == 'service_healthy'


def test_the_image_holds_the_entry_script():
    text = (ROOT / 'Dockerfile').read_text()
    assert re.search(r'^COPY wsgi\.py doc_store_worker\.py \./$', text, re.M)
    assert '/app/doc_store_worker.py' in text


def test_switch_ships_off_and_prefill_follows_setup():
    assert re.search(r'^DOCUMENT_STORE_ENABLED=false$', (ROOT / '.env.example').read_text(), re.M)
    assert "DOCUMENT_PREFILL_ENABLED = _bool('DOCUMENT_PREFILL_ENABLED', True)" in (ROOT / 'app' / 'config.py').read_text()


def test_medui_sh_switch_creates_and_removes_the_reader():
    text = (ROOT / 'medui.sh').read_text()
    assert 'DOCUMENT_STORE_ENABLED)' in text.replace('PIT_EXPORT_ENABLED DOCUMENT_STORE_ENABLED)', 'DOCUMENT_STORE_ENABLED)')
    assert 'DOCUMENT_STORE_ENABLED=false) has_container worker && compose --profile docstore rm -sf worker' in text
    assert 'compose --profile docstore up -d worker' in text
    start = text[text.index('cmd_start() {'):text.index('cmd_stop() {')]
    stop = text[text.index('cmd_stop() {'):text.index('app_svcs() {')]
    restart = text[text.index('cmd_restart() {'):text.index('cmd_reload() {')]
    assert 'if store_on && ! has_container worker; then compose --profile docstore up -d worker; fi' in restart
    assert 'store_on && svcs+=(worker)' in start and 'worker_follows_env' in start   # follows .env
    assert 'has_container worker && svcs+=(worker)' in stop
    assert '{ store_on || has_container worker; } && p+=(--profile docstore)' in text


def test_upgrade_stops_the_reader_before_migrating_and_starts_it_after():
    text = (ROOT / 'upgrade.sh').read_text()
    step6 = text[text.index('# ---- 6. database'):text.index('# ---- 7. seeds')]
    assert step6.index('stop worker') < step6.index('flask_cmd db upgrade')
    step8 = text[text.index('# ---- 8. start'):]
    assert step8.index('up -d --wait app') < step8.index('--profile docstore up -d worker')
    assert 'grep -qx worker && WORKER=1' in text and 'WORKER_ON=1' in text
    assert step8.index('if [ "$WORKER_ON" = 1 ]') < step8.index('rm -sf worker')    # .env off: removed
