"""Nightly encrypted backup to a network share, and restore (medui_os 0.67.0).

The script runs for real in a throwaway folder, with stand-ins for docker, sudo, mount and
systemctl, and test paths for /mnt, /etc/medui, /etc/fstab and /etc/systemd/system: nothing on
this computer is mounted, installed or changed. Encryption uses the real `age`; the tests that
need it are skipped where it isn't installed. Shares, logins, passwords and keys are invented.
"""
import json
import os
import pty
import re
import select
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = 'invented-Pa55 word'
SHARE = '//nas.invalid/medui_backup'
needs_age = pytest.mark.skipif(not (shutil.which('age') and shutil.which('age-keygen')),
                               reason='age is not installed')

DOCKER_STUB = r'''#!/usr/bin/env python3
import json, os, sys, tarfile, io
a = sys.argv[1:]
with open(os.environ['STUB_LOG'], 'a') as f:
    f.write(json.dumps(a) + '\n')
s = ' '.join(a)
if a[:1] == ['info'] or 'compose ls' in s:
    print('[]' if 'compose ls' in s else ''); sys.exit(0)
if ' ps ' in f' {s} ':
    print('db\napp'); sys.exit(0)
if 'pg_dump' in s:
    sys.stdout.buffer.write(b'PGDMP invented dump\n'); sys.exit(0)
if 'pg_restore --list' in s or 'pg_restore -l' in s:
    data = sys.stdin.buffer.read()
    if data.startswith(b'PGDMP'):
        print('215; 1259 16385 TABLE public users medui')
    sys.exit(0)
if 'pg_restore -U' in s:
    data = sys.stdin.buffer.read()
    with open(os.environ['STUB_LOG'] + '.restored', 'wb') as f:
        f.write(data)
    sys.exit(0)
if a[:1] == ['run'] and '-czf /backup/app_data.tgz' in s:
    host = [v for v in a if v.endswith(':/backup')][0][:-len(':/backup')]
    with tarfile.open(os.path.join(host, 'app_data.tgz'), 'w:gz') as t:
        b = b'invented app data\n'
        i = tarfile.TarInfo('./invented.txt'); i.size = len(b); t.addfile(i, io.BytesIO(b))
    sys.exit(0)
if 'python -c' in s:
    with open(os.environ['STUB_LOG'] + '.python', 'a') as f:
        f.write(a[-1] + '\n#----\n')
    sys.exit(0)
sys.exit(0)
'''


def _stub(bin_dir, name, body, shebang='#!/bin/sh\n'):
    p = bin_dir / name
    p.write_text(body if body.startswith('#!') else shebang + body + '\n')
    p.chmod(0o755)


def _keypair():
    out = subprocess.run(['age-keygen'], capture_output=True, text=True, check=True).stdout
    secret = re.search(r'^AGE-SECRET-KEY-1\S+', out, re.M).group(0)
    public = re.search(r'^# public key: (\S+)', out, re.M).group(1)
    return secret, public


@pytest.fixture
def inst(tmp_path):
    inst, bin_dir, mnt, etc, units = (tmp_path / n for n in ('inst', 'bin', 'mnt', 'etc', 'units'))
    for d in (bin_dir, mnt, etc, units):
        d.mkdir()
    for rel in ('medui.sh', 'compose.yaml', 'install.sh', 'scripts/env_edit.py', 'app/version.py'):
        (inst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, inst / rel)
    (inst / '.env').write_text('COMPOSE_PROJECT_NAME=medui_os\nMEDUI_ENCRYPTION_KEY=invented-old-fernet\n'
                               'SECRET_KEY=invented-old-secret\nBPSDB_HOST=invented-server-a\n')
    (inst / '.env').chmod(0o600)
    fstab = etc / 'fstab'
    fstab.write_text('# invented existing line\nUUID=0000 / ext4 defaults 0 1\n')
    log = tmp_path / 'calls.log'
    _stub(bin_dir, 'docker', DOCKER_STUB)
    _stub(bin_dir, 'sudo', f'echo "sudo $*" >> {log}\ncase "$1" in chown|apt-get|systemctl) exit 0;; esac\nexec "$@"')
    _stub(bin_dir, 'systemctl', 'exit 0')
    _stub(bin_dir, 'mount', f'echo "mount $*" >> {log}\n[ $# -eq 1 ] && touch "$1/.mounted"\nexit 0')
    _stub(bin_dir, 'umount', 'rm -f "$1/.mounted"; exit 0')
    _stub(bin_dir, 'mountpoint', '[ -e "$2/.mounted" ]')
    _stub(bin_dir, 'mount.cifs', 'exit 0')
    _stub(bin_dir, 'curl', 'echo ok')
    env = {**os.environ, 'PATH': f'{bin_dir}:{os.environ["PATH"]}', 'STUB_LOG': str(log),
           'MEDUI_TEST_MNT': str(mnt), 'MEDUI_TEST_ETC': str(etc / 'medui'), 'MEDUI_TEST_FSTAB': str(fstab),
           'MEDUI_TEST_SYSTEMD': str(units)}
    share = mnt / 'medui_os_backup'
    return type('Inst', (), dict(dir=inst, env=env, fstab=fstab, log=log, share=share, units=units,
                                  cred=etc / 'medui' / 'medui_os_backup.credentials'))


def _set_env(inst, **values):
    text = (inst.dir / '.env').read_text()
    for k, v in values.items():
        text = re.sub(rf'^{k}=.*\n', '', text, flags=re.M) + f'{k}={v}\n'
    (inst.dir / '.env').write_text(text)


def _mount(inst):
    inst.share.mkdir(exist_ok=True)
    (inst.share / '.mounted').touch()


def _sh(inst, *args, extra_env=None):
    return subprocess.run(['bash', './medui.sh', *args], cwd=inst.dir, env={**inst.env, **(extra_env or {})},
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def _sent(folder):
    return sorted(p.name for p in folder.glob('medui-*.tar.age'))


def _open(path, secret, dest):
    key = dest.parent / 'key.txt'
    key.write_text(secret + '\n')
    data = subprocess.run(['age', '-d', '-i', str(key), str(path)], capture_output=True, check=True).stdout
    dest.write_bytes(data)
    with tarfile.open(dest) as t:
        return sorted(n.lstrip('./') for n in t.getnames() if n not in ('.', './'))


# ---- the nightly run ---------------------------------------------------------------------------

def test_medui_sh_offers_the_commands():
    text = (ROOT / 'medui.sh').read_text()
    assert subprocess.run(['bash', '-n', str(ROOT / 'medui.sh')]).returncode == 0
    for line in ('backup-setup) cmd_backup_setup "$@" ;;', 'restore) cmd_restore "$@" ;;',
                 'backup) cmd_backup "$@" ;;'):
        assert line in text
    help_text = subprocess.run(['bash', str(ROOT / 'medui.sh'), 'help'], capture_output=True, text=True).stdout
    assert 'backup-setup [status|off]' in help_text and 'restore [--check]' in help_text
    assert 'Nothing here prints' in help_text


@needs_age
def test_nightly_sends_one_sealed_file_and_records_it(inst, tmp_path):
    secret, public = _keypair()
    _set_env(inst, BACKUP_AGE_RECIPIENT=public, BACKUP_MODE='versions', BACKUP_TIME='00:30')
    _mount(inst)
    r = _sh(inst, 'backup', '--nightly')
    assert r.returncode == 0, r.stdout + r.stderr
    sent = _sent(inst.share)
    version = re.search(r"'(.*)'", (ROOT / 'app/version.py').read_text().split('__version__')[1]).group(1)
    assert len(sent) == 1 and re.fullmatch(rf'medui-medui_os-\d{{4}}-\d\d-\d\d-\d{{4}}-{re.escape(version)}\.tar\.age', sent[0])
    assert (inst.share / (sent[0] + '.sha256')).exists()
    assert subprocess.run(['sha256sum', '-c', sent[0] + '.sha256'], cwd=inst.share, capture_output=True).returncode == 0
    assert (inst.share / sent[0]).read_bytes().startswith(b'age-encryption.org/v1')
    assert b'invented-old-secret' not in (inst.share / sent[0]).read_bytes()
    names = _open(inst.share / sent[0], secret, tmp_path / 'out.tar')
    assert {'medui.dump', 'env', 'app_data.tgz', 'version', 'commit'} <= set(names)
    assert not list((inst.dir / 'backups/.outgoing').glob('*'))           # nothing left to send
    assert len(list((inst.dir / 'backups').glob('*-nightly'))) == 1
    assert 'Read back from the share: it matches' in r.stdout
    py = Path(str(inst.log) + '.python').read_text()
    assert 'offhost_backup.record' in py and '"error": ""' in py and sent[0] in py
    assert '"verified": true' in py
    assert secret not in r.stdout and secret not in py


def _share_sha256sum(inst, behaviour):
    """sha256sum that can't read (deny) or misreads (wrong) files on the share; elsewhere the real one."""
    real = shutil.which('sha256sum')
    _stub(Path(inst.env['PATH'].split(':')[0]), 'sha256sum',
          f'case "$1" in {inst.share}/*) ' +
          ('echo "sha256sum: Permission denied" >&2; exit 1' if behaviour == 'deny'
           else 'echo "0000000000000000000000000000000000000000000000000000000000000000  $1"; exit 0') +
          f';; esac\nexec {real} "$@"')


@needs_age
def test_a_login_that_can_only_write_is_checked_before_sending(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1], BACKUP_MODE='versions')
    _mount(inst)
    _share_sha256sum(inst, 'deny')
    r = _sh(inst, 'backup', '--nightly')
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Couldn't read it back" in r.stdout and 'checked before sending' in r.stdout
    py = Path(str(inst.log) + '.python').read_text()
    assert '"verified": false' in py and '"error": ""' in py


@needs_age
def test_a_copy_that_reads_back_different_is_a_failure(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1], BACKUP_MODE='versions')
    _mount(inst)
    _share_sha256sum(inst, 'wrong')
    r = _sh(inst, 'backup', '--nightly')
    assert r.returncode == 1 and 'reads back different' in r.stdout
    assert 'read back different' in Path(str(inst.log) + '.python').read_text()


@needs_age
def test_nightly_without_the_share_fails_and_records_why(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1], BACKUP_MODE='versions')
    r = _sh(inst, 'backup', '--nightly')
    assert r.returncode == 1 and "share isn't mounted" in r.stdout
    assert not list((inst.dir / 'backups/.outgoing').glob('*'))
    assert 'the share isn' in Path(str(inst.log) + '.python').read_text()


def test_nightly_without_a_key_fails_before_backing_up(inst):
    _mount(inst)
    r = _sh(inst, 'backup', '--nightly')
    assert r.returncode == 1 and 'no backup key' in r.stdout
    assert 'pg_dump' not in inst.log.read_text()


@needs_age
def test_medui_keeps_the_set_rotates_and_prunes_its_own_files_only(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1], BACKUP_MODE='set')
    _mount(inst)
    daily = inst.share / 'daily'
    daily.mkdir()
    for d in range(1, 9):                                   # 8 older dailies of ours
        f = daily / f'medui-medui_os-2026-01-0{d}-0030-0.66.0.tar.age'
        f.write_text('x'); Path(str(f) + '.sha256').write_text('x')
    other = daily / 'medui-otherinst-2026-01-01-0030-0.66.0.tar.age'
    other.write_text('x')
    r = _sh(inst, 'backup', '--nightly', extra_env={'MEDUI_TEST_DOW': '7', 'MEDUI_TEST_DOM': '01'})
    assert r.returncode == 0, r.stdout + r.stderr
    ours = [n for n in _sent(daily) if n.startswith('medui-medui_os-')]
    assert len(ours) == 7 and 'medui-medui_os-2026-01-01-0030-0.66.0.tar.age' not in ours
    assert not (daily / 'medui-medui_os-2026-01-02-0030-0.66.0.tar.age.sha256').exists()
    assert other.exists()
    assert len(_sent(inst.share / 'weekly')) == 1 and len(_sent(inst.share / 'monthly')) == 1


@needs_age
def test_share_keeps_versions_mode_never_deletes_on_the_share(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1], BACKUP_MODE='versions')
    _mount(inst)
    for d in range(1, 30):
        (inst.share / f'medui-medui_os-2026-01-{d:02d}-0030-0.66.0.tar.age').write_text('x')
    assert _sh(inst, 'backup', '--nightly').returncode == 0
    assert len(_sent(inst.share)) == 30
    assert not (inst.share / 'daily').exists()


@needs_age
def test_only_the_last_two_nightly_folders_stay_here(inst):
    _set_env(inst, BACKUP_AGE_RECIPIENT=_keypair()[1])
    _mount(inst)
    for name in ('2026-01-01-0030-0.66.0-nightly', '2026-01-02-0030-0.66.0-nightly',
                 '2026-01-03-0030-0.66.0-nightly', '2026-01-01-1200-0.66.0-manual'):
        (inst.dir / 'backups' / name).mkdir(parents=True)
    assert _sh(inst, 'backup', '--nightly').returncode == 0
    left = sorted(p.name for p in (inst.dir / 'backups').iterdir() if not p.name.startswith('.'))
    assert len([n for n in left if n.endswith('-nightly')]) == 2
    assert '2026-01-03-0030-0.66.0-nightly' in left and '2026-01-01-1200-0.66.0-manual' in left


# ---- restore -----------------------------------------------------------------------------------

@pytest.fixture
def sealed(inst, tmp_path):
    if not shutil.which('age'):
        pytest.skip('age is not installed')
    secret, public = _keypair()
    _set_env(inst, BACKUP_AGE_RECIPIENT=public)
    _mount(inst)
    assert _sh(inst, 'backup', '--nightly').returncode == 0
    f = tmp_path / 'fetched'
    f.mkdir()
    name = _sent(inst.share)[0]
    shutil.copy2(inst.share / name, f / name)
    shutil.copy2(inst.share / (name + '.sha256'), f / (name + '.sha256'))
    key = tmp_path / 'backup-key.txt'
    key.write_text(f'# the MedUI backup key\n{secret}\n')
    return type('Sealed', (), dict(file=f / name, key=key))


def test_restore_check_opens_it_and_changes_nothing(inst, sealed):
    before = (inst.dir / '.env').read_text()
    r = _sh(inst, 'restore', '--check', '--key-file', str(sealed.key), str(sealed.file))
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'The checksum matches' in r.stdout and 'The key opens it' in r.stdout
    assert 'reads back (1 tables)' in r.stdout and 'Nothing was changed' in r.stdout
    assert (inst.dir / '.env').read_text() == before
    assert 'dropdb' not in inst.log.read_text()
    assert not list((inst.dir / 'backups').glob('.restore-*'))         # the working folder is gone


def test_restore_refuses_the_wrong_key_and_a_damaged_file(inst, sealed, tmp_path):
    other = tmp_path / 'other.txt'
    other.write_text(_keypair()[0] + '\n')
    r = _sh(inst, 'restore', '--check', '--key-file', str(other), str(sealed.file))
    assert r.returncode != 0 and "Couldn't open it" in r.stderr
    with open(sealed.file, 'ab') as f:
        f.write(b'junk')
    r = _sh(inst, 'restore', '--check', '--key-file', str(sealed.key), str(sealed.file))
    assert r.returncode != 0 and "doesn't match its .sha256" in r.stderr


def test_restore_replaces_the_database_and_takes_only_the_two_keys(inst, sealed):
    _set_env(inst, MEDUI_ENCRYPTION_KEY='invented-new-fernet', SECRET_KEY='invented-new-secret',
             BPSDB_HOST='invented-server-b', MESSAGING_ENABLED='true')
    r = _sh(inst, 'restore', '--yes', '--key-file', str(sealed.key), str(sealed.file))
    assert r.returncode == 0, r.stdout + r.stderr
    env = (inst.dir / '.env').read_text()
    assert 'MEDUI_ENCRYPTION_KEY=invented-old-fernet' in env and 'SECRET_KEY=invented-old-secret' in env
    assert 'BPSDB_HOST=invented-server-b' in env                      # this computer's settings stay
    assert 'MESSAGING_ENABLED=false' in env and 'MESSAGING_ENABLED' in r.stdout
    assert 'BPSDB_HOST' in r.stdout and 'invented-server' not in r.stdout   # names only, no values
    calls = inst.log.read_text()
    assert 'dropdb' in calls and calls.index('pg_dump') < calls.index('dropdb')   # safety backup first
    assert Path(str(inst.log) + '.restored').read_bytes().startswith(b'PGDMP')
    assert list((inst.dir / 'backups').glob('*-before-restore'))


def test_restore_refuses_another_release(inst, sealed):
    (inst.dir / 'app/version.py').write_text("__version__ = '9.9.9'\n")
    r = _sh(inst, 'restore', '--yes', '--key-file', str(sealed.key), str(sealed.file))
    assert r.returncode != 0 and 'this installation is 9.9.9' in r.stderr
    assert 'dropdb' not in inst.log.read_text()


# ---- setup -------------------------------------------------------------------------------------

def _converse(inst, args, steps, timeout=60):
    """Run medui.sh at a terminal. steps: (prompt regex, answer or callable(output) -> answer)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(['bash', './medui.sh', *args], cwd=inst.dir, env=inst.env,
                            stdin=slave, stdout=slave, stderr=slave, close_fds=True)
    os.close(slave)
    out, pos, steps, deadline = '', 0, list(steps), time.time() + timeout
    while time.time() < deadline:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk.decode(errors='replace')
        if steps and re.search(steps[0][0], out[pos:]):
            pattern, answer = steps.pop(0)
            pos = len(out)
            os.write(master, ((answer(out) if callable(answer) else answer) + '\n').encode())
        if proc.poll() is not None and not r:
            break
    proc.wait(timeout=5)
    os.close(master)
    return proc.returncode, out


def _secret_tail(out):
    return re.search(r'AGE-SECRET-KEY-1\S+', out).group(0)[-6:]


SETUP = [(r'Share \(', SHARE), (r'Login \(', 'medui_writer'), (r'Its password', PASSWORD),
         (r'1 or 2', '1'), (r'Time each night', '')]


@needs_age
def test_setup_connects_the_share_makes_the_key_and_the_timer(inst):
    code, out = _converse(inst, ['backup-setup'], SETUP + [(r'last 6 characters', _secret_tail)])
    assert code == 0, out
    secret = re.search(r'AGE-SECRET-KEY-1\S+', out).group(0)
    line = [l for l in inst.fstab.read_text().splitlines() if 'medui_os_backup' in l][0]
    assert line.startswith(SHARE + ' ') and ' cifs ' in line and 'noauto' in line
    assert f'credentials={inst.cred}' in line and PASSWORD.split()[0] not in line
    assert inst.cred.read_text() == f'username=medui_writer\npassword={PASSWORD}\n'
    assert oct(inst.cred.stat().st_mode & 0o777) == '0o600'
    service = (inst.units / 'medui-backup-medui_os.service').read_text()
    timer = (inst.units / 'medui-backup-medui_os.timer').read_text()
    assert 'ExecStartPre=-+/usr/bin/mount ' in service and 'ExecStopPost=-+/usr/bin/umount ' in service
    assert 'backup --nightly' in service and re.search(r'^User=\S+$', service, re.M)
    assert 'OnCalendar=*-*-* 00:30:00' in timer and 'Persistent=true' in timer
    env = (inst.dir / '.env').read_text()
    assert re.search(r'^BACKUP_AGE_RECIPIENT=age1\w+$', env, re.M)
    assert 'BACKUP_MODE=versions' in env and 'BACKUP_TIME=00:30' in env
    for f in (inst.dir / '.env', inst.fstab, inst.cred, inst.units / 'medui-backup-medui_os.service'):
        assert secret not in f.read_text()                               # the private key is kept nowhere
    calls = inst.log.read_text()
    assert 'systemctl enable --now medui-backup-medui_os.timer' in calls
    assert 'systemctl start medui-backup-medui_os.service' in calls
    assert not (inst.share / '.mounted').exists()                        # left unmounted


@needs_age
def test_setup_changes_nothing_until_the_key_is_confirmed(inst):
    before = (inst.dir / '.env').read_text()
    code, out = _converse(inst, ['backup-setup'], SETUP + [(r'last 6 characters', 'nope'),
                                                          (r'last 6 characters', 'nope'),
                                                          (r'last 6 characters', 'nope')])
    assert code != 0 and 'Nothing was changed' in out
    assert 'medui_os_backup' not in inst.fstab.read_text()
    assert not inst.cred.exists() and not list(inst.units.iterdir())
    assert (inst.dir / '.env').read_text() == before


@needs_age
def test_setup_off_removes_the_timer_and_the_password(inst):
    assert _converse(inst, ['backup-setup'], SETUP + [(r'last 6 characters', _secret_tail)])[0] == 0
    code, out = _converse(inst, ['backup-setup', 'off'], [(r'Stop it', 'y')])
    assert code == 0, out
    assert not list(inst.units.iterdir()) and not inst.cred.exists()
    assert 'medui_os_backup' not in inst.fstab.read_text()
    assert 'BACKUP_AGE_RECIPIENT=age1' in (inst.dir / '.env').read_text()   # the key stays for restores
    assert 'configure' in Path(str(inst.log) + '.python').read_text()


# ---- App Monitor -------------------------------------------------------------------------------

DB_URL = os.environ.get('MEDUI_TEST_DATABASE_URL', '')
needs_db = pytest.mark.skipif(not DB_URL.rstrip('/').endswith('_test'),
                              reason='MEDUI_TEST_DATABASE_URL (a throwaway *_test database) not set')


@pytest.fixture
def ctx(monkeypatch):
    from types import SimpleNamespace
    from app import create_app
    from app import config as app_config
    from app.extensions import db
    from app.models.user import User
    for name in dir(app_config):
        cls = getattr(app_config, name)
        if isinstance(cls, type) and hasattr(cls, 'SQLALCHEMY_DATABASE_URI'):
            monkeypatch.setattr(cls, 'SQLALCHEMY_DATABASE_URI', DB_URL)
    app = create_app('dev')
    app.config.update(TESTING=True, SERVER_NAME='test.local', WTF_CSRF_ENABLED=False, BPSDB_URI='DRIVER=fake;')
    with app.app_context():
        if not db.engine.url.database or not db.engine.url.database.endswith('_test'):
            pytest.exit('Refusing to run: the app is not connected to a *_test database.', returncode=2)
        db.drop_all()
        db.create_all()
        admin = User(username='lead', display_name='Lead', security_level=9, password_hash='x')
        db.session.add(admin)
        db.session.commit()
        yield SimpleNamespace(app=app, db=db, admin=admin)
        db.session.remove()
        db.drop_all()


@needs_db
def test_status_none_until_set_up_then_overdue_after_36_hours(ctx):
    from datetime import datetime, timedelta
    from app.services import offhost_backup as ob
    assert ob.status() is None
    ob.configure(True, mode='versions', time='00:30', share=SHARE)
    s = ob.status()
    assert s['last_ok'] is None and not s['overdue']                  # just set up
    t0 = datetime(2026, 12, 20, 0, 30)
    ob.record({'file': 'medui-medui_os-2026-12-20-0030-0.67.0.tar.age', 'size': 3 * 1024 * 1024,
               'error': '', 'mode': 'versions', 'verified': True}, now=t0)
    s = ob.status(now=t0 + timedelta(hours=10))
    assert not s['overdue'] and not s['failed'] and s['last_ok']['size'] == '3.0 MB'
    assert s['last_ok']['verified']
    assert s['mode'] == 'the share keeps older copies'
    ob.record({'file': 'medui-x.tar.age', 'size': 0, 'error': "the share isn't mounted", 'mode': 'versions'},
              now=t0 + timedelta(days=1))
    s = ob.status(now=t0 + timedelta(hours=37))
    assert s['overdue'] and s['failed'] and "isn't mounted" in s['error']
    assert s['last_ok']['file'].endswith('0030-0.67.0.tar.age')       # the last good one still shows
    ob.configure(False)
    assert ob.status() is None


@needs_db
def test_app_monitor_shows_the_backup_row_only_when_set_up(ctx):
    from flask import g
    from app.services import offhost_backup as ob

    def page():
        g.pop('_login_user', None)
        c = ctx.app.test_client()
        with c.session_transaction() as s:
            s['_user_id'] = str(ctx.admin.id)
            s['_fresh'] = True
        r = c.get('/setup/tab/app-monitor')
        assert r.status_code == 200
        return r.get_data(as_text=True)

    assert 'Backup to the share' not in page()
    ob.configure(True, mode='set', time='00:30', share=SHARE)
    html = page()
    assert 'Backup to the share' in html and SHARE in html and 'not yet' in html
    ob.record({'file': 'medui-medui_os-2026-12-20-0030-0.67.0.tar.age', 'size': 2048, 'error': '', 'mode': 'set'})
    html = page()
    assert 'checked before sending (the login can only write)' in html and '2.0 KB' in html
    assert 'overdue' not in html
    ob.record({'file': 'medui-medui_os-2026-12-21-0030-0.67.0.tar.age', 'size': 2048, 'error': '', 'mode': 'set',
               'verified': True})
    assert 'read back from the share and matched' in page()
