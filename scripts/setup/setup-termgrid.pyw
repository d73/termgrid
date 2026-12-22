"""Bootstrap a private environment without activating a console window."""
import os
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
# A direct script launch initially has only this script's directory on its import path.
sys.path.insert(0, str(ROOT))
from backend.error_report import format_error, report  # noqa: E402
from backend.instance_lock import InstanceBusy, InstanceLock  # noqa: E402
from backend.paths import app_root, open_runtime_log, runtime_log_path  # noqa: E402

ROOT = app_root()
DATA = ROOT / 'data'
VENV = DATA / '.venv'
MARKER = DATA / '.termgrid-setup-pending'
FLAGS = subprocess.CREATE_NO_WINDOW


def notice(message):
    try:
        subprocess.Popen(['powershell.exe', '-NoProfile', '-WindowStyle', 'Hidden',
                          '-ExecutionPolicy', 'Bypass', '-File', str(ROOT / 'scripts' / 'setup' / 'setup-notice.ps1')],
                         env={**os.environ, 'TERMGRID_NOTICE': message},
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=FLAGS)
    except OSError:
        pass


def main():
    DATA.mkdir(exist_ok=True)
    (ROOT / 'logs').mkdir(exist_ok=True)
    try:
        lock = InstanceLock(ROOT / 'logs' / '.termgrid-setup.lock')
    except InstanceBusy:
        return 0  # Another first launch is already installing.
    try:
        log_path = runtime_log_path(ROOT, 'setup.log')
        with open_runtime_log(log_path, encoding='utf-8', buffering=1) as log:
            try:
                if sys.version_info < (3, 12):  # noqa: UP036 - bootstrap runs before version validation
                    raise RuntimeError('Setup requires Python 3.12 or newer.')
                target = VENV / 'Scripts' / 'python.exe'
                target_windowless = target.with_name('pythonw.exe')
                if VENV.exists() and not MARKER.is_file():
                    if target_windowless.is_file():
                        # This launcher selected setup before another finished it.
                        return 0
                    raise RuntimeError(f'Existing environment is incomplete; inspect {VENV} before retrying.')
                if not MARKER.is_file():
                    MARKER.write_text('Termgrid setup in progress\n', encoding='utf-8')
                setup_only = os.environ.get("DTU_SETUP_ONLY") == "1"
                if not setup_only:
                    notice('Installing Termgrid dependencies. This may take a few minutes.')
                python = Path(sys.executable).with_name('python.exe')
                clean_env = os.environ.copy()
                clean_env['PYTHONDONTWRITEBYTECODE'] = '1'
                clean_env.pop('PYTHONPATH', None)
                clean_env.pop('PYTHONHOME', None)
                subprocess.run([str(python), '-m', 'venv', str(VENV)], check=True,
                               env=clean_env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=FLAGS)
                lockfile = Path(__file__).resolve().with_name('requirements.lock')
                subprocess.run([str(target), '-m', 'pip', 'install', '--disable-pip-version-check',
                                '--no-input', '--require-hashes', '--only-binary=:all:', '-r', str(lockfile)],
                               check=True, env=clean_env, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=log, creationflags=FLAGS)
                MARKER.unlink()
                if setup_only:
                    return 0
                subprocess.Popen([str(target_windowless), '-m', 'backend.launch_entry'],
                                 cwd=ROOT, env=clean_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 creationflags=FLAGS | subprocess.DETACHED_PROCESS)
                print('Setup completed.', file=log)
                return 0
            except Exception as exc:
                traceback.print_exc(file=log)
                report(format_error('Setup failed:', exc, f'See {log_path} for details.'))
                return 1
    finally:
        lock.close()


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        report(format_error('Setup failed:', exc, f'Data directory: {DATA}'))
        raise
