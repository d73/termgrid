import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend.instance_config import apply_instance_config, auto_tile

ROOT = Path(__file__).resolve().parent.parent


class InstanceConfigTests(unittest.TestCase):
    def test_automatic_tiling_matches_browser(self):
        script = '''import { autoRetile } from './static/grid.js';
const result = [];
for (let n = 0; n <= 32; n++) {
  const layout = Object.fromEntries(Array.from({length:n}, (_, i) => [`p${i}`, {x:0, y:i, w:3, h:3}]));
  result.push(autoRetile(layout));
}
console.log(JSON.stringify(result));'''
        browser = json.loads(subprocess.check_output(['node', '--input-type=module', '-e', script], cwd=ROOT, text=True))
        self.assertEqual(browser, [auto_tile([f'p{i}' for i in range(n)]) for n in range(33)])

    def test_invalid_config_does_not_change_saved_files(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'panes.json').write_text('[]')
            (data / 'settings.json').write_text('{"workspaces": []}')
            config = json.loads((ROOT / 'ai.json').read_text())
            config['workspaces'][0]['panes'] = ['cmd', 'cmd']
            config_path = data / 'bad.json'
            config_path.write_text(json.dumps(config))
            before = (data / 'panes.json').read_bytes(), (data / 'settings.json').read_bytes()
            with self.assertRaises(ValueError):
                apply_instance_config(config_path, data, ROOT)
            self.assertEqual(before, ((data / 'panes.json').read_bytes(), (data / 'settings.json').read_bytes()))

    def test_portable_config_uses_bundled_wrapper_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'panes.json').write_text('[]')
            (data / 'settings.json').write_text('{"workspaces": []}')
            apply_instance_config(ROOT / 'ai.json', data, ROOT, portable=True)
            panes = json.loads((data / 'panes.json').read_text())
            codex = next(p for p in panes if p['id'] == 'c1')
            self.assertEqual(codex['command'][0], str(ROOT / '_bootstrap' / 'python.exe'))
            self.assertEqual(codex['command'][1], str(ROOT / '_bootstrap' / 'wrapper_runner.py'))
