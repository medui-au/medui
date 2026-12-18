"""upgrade.sh when the PIT folder's share has stopped answering, and what it advises when it stops (medui_os 0.75.2).

The script runs for real in a throwaway repository, with stand-ins for docker, sudo, mount, umount and curl, and
test paths for /etc/fstab and the list of mounts: nothing on this computer is mounted, stopped or changed."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not shutil.which('git'), reason='needs git')


def _git(cwd, *args):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], cwd=cwd, check=True, capture_output=True)


def _stub(bin_dir, name, body):
    p = bin_dir / name
    p.write_text('#!/bin/bash\n' + body + '\n')
    p.chmod(0o755)


@pytest.fixture
def up(tmp_path):
    src, bare, inst, bin_dir, pit = (tmp_path / n for n in ('src', 'origin.git', 'inst', 'bin', 'share_pit'))
    for d in (src / 'app', bin_dir, pit):
        d.mkdir(parents=True)
    for rel in ('upgrade.sh', 'compose.yaml', 'install.sh', 'app/version.py', 'CHANGELOG.md', '.gitignore'):
        shutil.copy2(ROOT / rel, src / rel)
    version = (src / 'app/version.py').read_text()
    new = version.split("__version__ = '")[1].split("'")[0]
    (src / 'app/version.py').write_text(version.replace(f"'{new}'", "'0.0.1'"))
    _git(src, 'init', '-q', '-b', 'main')
    _git(src, 'add', '-A')
    _git(src, 'commit', '-qm', 'installed')
    _git(tmp_path, 'clone', '-q', '--bare', str(src), str(bare))
    _git(tmp_path, 'clone', '-q', str(bare), str(inst))
    (src / 'app/version.py').write_text(version)
    _git(src, 'commit', '-qam', 'new release')
    _git(src, 'push', '-q', str(bare), 'main')
    (inst / '.env').write_text(f'COMPOSE_PROJECT_NAME=medui_os\nOCR_ENABLED=false\nPIT_HOST_DIR={pit}\n')
    log, mounts, fstab = tmp_path / 'calls.log', tmp_path / 'mounts', tmp_path / 'fstab'
    log.write_text('')
    mounts.write_text(f'//example/pit {pit} cifs rw 0 0\n')
    fstab.write_text(f'//example/pit {pit} cifs rw 0 0\n')
    _stub(bin_dir, 'sudo', f'echo "sudo $*" >> {log}\nexec "$@"')
    _stub(bin_dir, 'umount', f'[ -e {tmp_path}/no_umount ] && exit 1\n: > {mounts}; rm -f {tmp_path}/dead')
    _stub(bin_dir, 'mount', f'[ -e {tmp_path}/back ] || exit 32\ncat {fstab} > {mounts}')
    _stub(bin_dir, 'ls', f'[ -e {tmp_path}/dead ] && [ "${{!#}}" = "{pit}" ] && exit 2\nexec /bin/ls "$@"')
    _stub(bin_dir, 'curl', f'echo \'{{"version": "{new}"}}\'')
    # A container can't be made while the share is dead, or when told to fail at one command.
    _stub(bin_dir, 'docker', f'''echo "docker $*" >> {log}
case "$*" in
  *"--status running"*) echo db ;;
  *"ps -a --services"*) echo app ;;
  *pg_dump*) echo dump ;;
  *"pg_restore --list"*) cat >/dev/null; echo "1; 2 TABLE x" ;;
  *alembic_version*) cat {tmp_path}/rev ;;
  *" run --rm app "*)
    [ -e {tmp_path}/dead ] && {{ echo "mkdir: file exists" >&2; exit 1; }}
    [ -e {tmp_path}/fail ] && case "$*" in *"$(cat {tmp_path}/fail)") exit 1 ;; esac ;;
esac
exit 0''')
    (tmp_path / 'rev').write_text('aaa\n')
    env = {**os.environ, 'PATH': f'{bin_dir}:{os.environ["PATH"]}', 'MEDUI_TEST_FSTAB': str(fstab), 'MEDUI_TEST_MOUNTS': str(mounts)}
    env.pop('MEDUI_UPGRADE_HANDOFF', None)

    def go(*args):
        r = subprocess.run(['bash', './upgrade.sh', '--yes', *args], cwd=inst, env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr, log.read_text()
    return type('Up', (), dict(go=staticmethod(go), tmp=tmp_path, pit=pit, mounts=mounts, inst=inst))


def test_a_share_that_answers_is_left_alone(up):
    code, out, calls = up.go()
    assert code == 0, out
    assert 'sudo' not in calls and "isn't answering" not in out and "isn't connected" not in out
    # The trial start comes after the build and before the running version is stopped.
    assert calls.index('build app') < calls.index('run --rm app true') < calls.index('stop app') < calls.index('db upgrade')


def test_a_dead_share_is_let_go_and_the_upgrade_finishes(up):
    (up.tmp / 'dead').touch()
    code, out, calls = up.go()
    assert code == 0, out
    assert "isn't answering" in out and 'Going on without it' in out
    assert calls.index(f'sudo umount -l {up.pit}') < calls.index('pg_dump') < calls.index('stop app')
    assert out.index('Upgraded from') < out.index("PIT export can't reach Best Practice") and f'sudo mount {up.pit}' in out


def test_a_share_that_is_back_is_connected_again(up):
    (up.tmp / 'dead').touch()
    (up.tmp / 'back').touch()
    code, out, _calls = up.go()
    assert code == 0 and 'PIT folder connected again' in out and "can't reach Best Practice" not in out


def test_a_dry_run_only_reports_it(up):
    (up.tmp / 'dead').touch()
    code, out, calls = up.go('--dry-run')
    assert code == 0 and "isn't answering" in out and 'sudo' not in calls and 'stop app' not in calls


def test_when_it_can_not_be_let_go_nothing_is_changed(up):
    (up.tmp / 'dead').touch()
    (up.tmp / 'no_umount').touch()
    code, out, calls = up.go()
    assert code == 1 and 'Nothing was changed' in out and 'pg_dump' not in calls and 'stop app' not in calls
    assert not (up.inst / 'backups').exists()


def test_a_share_that_is_not_connected_is_only_mentioned(up):
    up.mounts.write_text('')
    code, out, calls = up.go()
    assert code == 0 and "isn't connected" in out and 'sudo umount' not in calls


def test_a_failed_trial_start_leaves_medui_running(up):
    (up.tmp / 'fail').write_text('app true')
    code, out, calls = up.go()
    assert code == 1 and 'MedUI is still running the previous version' in out
    assert 'stop app' not in calls and 'dropdb' not in out
    assert 'image tag medui_os-app:previous medui_os-app:latest' in out


def test_no_restore_is_advised_when_the_database_did_not_change(up):
    (up.tmp / 'fail').write_text('db upgrade')
    code, out, _calls = up.go()
    assert code == 1 and 'nothing to restore' in out and 'dropdb' not in out and 'up -d --wait app' in out


def test_the_restore_is_advised_once_the_database_may_have_changed(up):
    (up.tmp / 'fail').write_text('install defaults')
    code, out, _calls = up.go()
    assert code == 1 and 'stopped at: default settings' in out and 'dropdb' in out and 'pg_restore' in out
