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
    def run_batch(self, app, script, *args):
        env = os.environ.copy()
        env['PYTHONHOME'] = sys.base_prefix
        env.pop('PYTHONPATH', None)
        command = '"' + subprocess.list2cmdline([str(app / script), *args]) + '"'
        return subprocess.run(f'"{os.environ["ComSpec"]}" /d /s /c {command}',
                              cwd=app, env=env, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

    def test_stop_selects_profile_and_forwards_force(self):
        with tempfile.TemporaryDirectory(dir=TEMP, prefix='control scripts ') as directory:
            app = Path(directory)
            shutil.copy2(ROOT / 'stop.bat', app)
            python = app / '.venv' / 'Scripts' / 'python.exe'
            python.parent.mkdir(parents=True)
            shutil.copy2(sys.executable, python)
            shutil.copy2(Path(sys.prefix) / 'pyvenv.cfg', app / '.venv' / 'pyvenv.cfg')
            package = app / 'backend'
            package.mkdir()
            (package / '__init__.py').touch()
            marker = 'import json, os, sys\nfrom pathlib import Path\nPath("result.json").write_text(json.dumps({"args": sys.argv[1:], "profile": os.environ.get("TERMGRID_PROFILE"), "data": os.environ.get("TERMGRID_DATA_DIR")}))\n'
            for name in ('control', 'control_entry'):
                (package / f'{name}.py').write_text(marker)
            config = app / 'test config.json'
            config.write_text('{}')
            result = self.run_batch(app, 'stop.bat', '--config', str(config), '--force')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((app / 'result.json').read_text())['args'], [str(config), 'stop', '--force'])
            for name in ('generic.json', 'generic.jsonc'):
                with self.subTest(default=name):
                    (app / name).write_text('{}', encoding='utf-8')
                    result = self.run_batch(app, 'stop.bat', '--force')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    generic = json.loads((app / 'result.json').read_text())
                    self.assertEqual(generic['args'], [str(app / name), 'stop', '--force'])
            self.assertNotEqual(self.run_batch(app, 'stop.bat', '--config').returncode, 0)
            self.assertNotEqual(self.run_batch(app, 'stop.bat', '--force', 'extra').returncode, 0)

    def test_restart_forwards_config_and_does_not_start_after_refusal(self):
        with tempfile.TemporaryDirectory(dir=TEMP, prefix='restart scripts ') as directory:
            app = Path(directory)
            shutil.copy2(ROOT / 'restart.bat', app)
            (app / 'stop.bat').write_text('@echo off\necho(%*>stop-args.txt\nexit /b %TEST_STOP_RESULT%\n')
            (app / 'start.bat').write_text('@echo off\necho(%*>start-args.txt\nexit /b 0\n')
            config = app / 'test config.json'
            with patch.dict(os.environ, {'TEST_STOP_RESULT': '0'}):
                self.assertEqual(self.run_batch(app, 'restart.bat', '--config', str(config), '--force').returncode, 0)
            self.assertIn('--force', (app / 'stop-args.txt').read_text())
            self.assertIn(str(config), (app / 'start-args.txt').read_text())
            (app / 'start-args.txt').unlink()
            with patch.dict(os.environ, {'TEST_STOP_RESULT': '0'}):
                self.assertEqual(self.run_batch(app, 'restart.bat').returncode, 0)
            self.assertFalse((app / 'stop-args.txt').read_text().strip())
            self.assertFalse((app / 'start-args.txt').read_text().strip())
            (app / 'start-args.txt').unlink()
            (app / 'stop.bat').write_text('@echo off\nexit /b 1\n')
            with patch.dict(os.environ, {'TEST_STOP_RESULT': '1'}):
                self.assertNotEqual(self.run_batch(app, 'restart.bat', '--config', str(config)).returncode, 0)
            self.assertFalse((app / 'start-args.txt').exists())
