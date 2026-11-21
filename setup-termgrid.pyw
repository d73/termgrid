"""Bootstrap a private environment without activating a console window."""
import os
from pathlib import Path
import subprocess
import sys
import tomllib
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from termgrid.instance_lock import InstanceLock

DATA = ROOT / 'data'
VENV = ROOT / '.venv'
MARKER = ROOT / '.termgrid-setup-pending'
FLAGS = subprocess.CREATE_NO_WINDOW


def notice(message):
    try:
        subprocess.Popen(['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden',
                          '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'setup-notice.ps1')],
                         env={**os.environ, 'TERMGRID_NOTICE': message},
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=FLAGS)
    except OSError:
        pass


def main():
    DATA.mkdir(exist_ok=True)
    try:
        lock = InstanceLock(DATA / '.termgrid-setup.lock')
    except RuntimeError:
        return 0  # Another first launch is already installing.
    try:
        with (DATA / 'setup.log').open('a', encoding='utf-8', buffering=1) as log:
            try:
                if VENV.exists() and not MARKER.is_file():
                    raise RuntimeError(f'Existing environment is incomplete; inspect {VENV} before retrying.')
                if not VENV.exists():
                    MARKER.write_text('Termgrid setup in progress\n', encoding='utf-8')
                notice('Installing Termgrid dependencies. This may take a few minutes.')
                python = Path(sys.executable).with_name('python.exe')
                clean_env = os.environ.copy()
                clean_env.pop('PYTHONPATH', None)
                clean_env.pop('PYTHONHOME', None)
                subprocess.run([str(python), '-m', 'venv', str(VENV)], check=True,
                               env=clean_env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=FLAGS)
                with (ROOT / 'pyproject.toml').open('rb') as config:
                    project = tomllib.load(config)['project']
                dependencies = project['dependencies'] + project.get('optional-dependencies', {}).get('activity', [])
                target = VENV / 'Scripts' / 'python.exe'
                subprocess.run([str(target), '-m', 'pip', 'install', '--disable-pip-version-check',
                                '--no-input', *dependencies], check=True, env=clean_env, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=log, creationflags=FLAGS)
                MARKER.unlink()
                subprocess.Popen([str(target.with_name('pythonw.exe')), '-m', 'termgrid.launcher'],
                                 cwd=ROOT, env=clean_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 creationflags=FLAGS | subprocess.DETACHED_PROCESS)
                print('Setup completed.', file=log)
                return 0
            except Exception:
                traceback.print_exc(file=log)
                notice(f'Setup failed. See {DATA / "setup.log"} for details.')
                return 1
    finally:
        lock.close()


if __name__ == '__main__':
    raise SystemExit(main())
