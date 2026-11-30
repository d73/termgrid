"""Exercise the shared batch controls without starting or stopping a real server."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._test_paths import TEMP

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.name == 'nt', 'Windows batch scripts')
class ControlScriptsTests(unittest.TestCase):
    def install_control_fixture(self, app):
        helpers = app / 'scripts' / 'setup'
        helpers.mkdir(parents=True)
        for name in ('control.bat', 'interactive-console.ps1'):
            shutil.copy2(ROOT / 'scripts' / 'setup' / name, helpers / name)
        venv = app / 'data' / '.venv'
        python = venv / 'Scripts' / 'python.exe'
        python.parent.mkdir(parents=True)
        shutil.copy2(sys.executable, python)
        shutil.copy2(Path(sys.prefix) / 'pyvenv.cfg', venv / 'pyvenv.cfg')
        package = app / 'backend'
        package.mkdir()
        (package / '__init__.py').touch()
        (package / 'control.py').write_text(
            "import json, os, sys\nfrom pathlib import Path\n"
            "Path('result.json').write_text(json.dumps(sys.argv[1:]))\n"
            "Path('interpreter.txt').write_text(sys.executable)\n"
            "raise SystemExit(int(os.environ.get('TEST_CONTROL_RESULT', '0')))\n", encoding='utf-8',
        )

    def run_batch(self, app, script, *args):
        env = os.environ.copy()
        env['PYTHONHOME'] = sys.base_prefix
        env.pop('PYTHONPATH', None)
        env.pop('PYTHONDONTWRITEBYTECODE', None)
        command = '"' + subprocess.list2cmdline([str(app / script), *args]) + '"'
        return subprocess.run(f'"{os.environ["ComSpec"]}" /d /s /c {command}',
                              cwd=app, env=env, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_stop_selects_profile_and_forwards_force(self):
        with tempfile.TemporaryDirectory(dir=TEMP, prefix='control scripts ') as directory:
            app = Path(directory)
            shutil.copy2(ROOT / 'stop.bat', app)
            self.install_control_fixture(app)
            config = app / 'test config.json'
            config.write_text('{}')
            result = self.run_batch(app, 'stop.bat', '--config', str(config), '--force')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((app / 'result.json').read_text()), ['stop', '--config', str(config), '--force'])
            self.assertEqual(Path((app / 'interpreter.txt').read_text()), app / 'data' / '.venv' / 'Scripts' / 'python.exe')
            self.assertFalse((app / 'backend' / '__pycache__').exists())
            result = self.run_batch(app, 'stop.bat', '--force')
            self.assertEqual(result.returncode, 0, result.stderr)
            args = json.loads((app / 'result.json').read_text())
            self.assertEqual(args, ['stop', '--config', str(app / 'default.jsonc'), '--force'])
            self.assertNotEqual(self.run_batch(app, 'stop.bat', '--config').returncode, 0)
            self.assertNotEqual(self.run_batch(app, 'stop.bat', '--force', 'extra').returncode, 0)

    def test_stop_can_use_legacy_environment_while_migration_is_pending(self):
        with tempfile.TemporaryDirectory(dir=TEMP, prefix='control migration ') as directory:
            app = Path(directory)
            shutil.copy2(ROOT / 'stop.bat', app)
            self.install_control_fixture(app)
            legacy = app / '.venv'
            shutil.copytree(app / 'data' / '.venv', legacy)
            (app / 'data' / '.termgrid-setup-pending').touch()
            result = self.run_batch(app, 'stop.bat')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path((app / 'interpreter.txt').read_text()), legacy / 'Scripts' / 'python.exe')
            self.assertFalse((app / 'backend' / '__pycache__').exists())

    def test_restart_forwards_config_and_does_not_start_after_refusal(self):
        with tempfile.TemporaryDirectory(dir=TEMP, prefix='restart scripts ') as directory:
            app = Path(directory)
            shutil.copy2(ROOT / 'restart.bat', app)
            self.install_control_fixture(app)
            (app / 'start.bat').write_text('@echo off\necho(%*>start-args.txt\nexit /b 0\n')
            config = app / 'test config.json'
            with patch.dict(os.environ, {'TEST_CONTROL_RESULT': '0'}):
                self.assertEqual(self.run_batch(app, 'restart.bat', '--config', str(config), '--force').returncode, 0)
            self.assertEqual(json.loads((app / 'result.json').read_text()),
                             ['restart', '--config', str(config), '--force'])
            self.assertIn(str(config), (app / 'start-args.txt').read_text())
            (app / 'start-args.txt').unlink()
            with patch.dict(os.environ, {'TEST_CONTROL_RESULT': '0'}):
                self.assertEqual(self.run_batch(app, 'restart.bat').returncode, 0)
            default = str(app / 'default.jsonc')
            self.assertEqual(json.loads((app / 'result.json').read_text()), ['restart', '--config', default])
            self.assertIn(default, (app / 'start-args.txt').read_text())
            (app / 'start-args.txt').unlink()
            with patch.dict(os.environ, {'TEST_CONTROL_RESULT': '1'}):
                self.assertNotEqual(self.run_batch(app, 'restart.bat', '--config', str(config)).returncode, 0)
            self.assertFalse((app / 'start-args.txt').exists())
