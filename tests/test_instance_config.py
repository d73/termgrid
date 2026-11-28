import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend.instance_config import apply_instance_config, auto_tile
from tests._test_paths import TEMP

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

    def test_saved_ui_agents_without_a_workspace_are_pruned(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            data = Path(directory)
            pane_file = data / 'panes.json'
            definitions = [
                {'id': pane_id, 'title': pane_id, 'role': role, 'command': ['cmd.exe'],
                 'cwd': str(data), 'autoStart': True}
                for pane_id, role in [('agent-closed', 'codex'), ('agent-placed', 'codex'),
                                      ('agent-configured', 'codex'), ('agent-shell', 'custom')]
            ]
            pane_file.write_text(json.dumps(definitions), encoding='utf-8')
            config = json.loads((ROOT / 'ai.json').read_text(encoding='utf-8'))
            config['panes'].append({'id': 'agent-configured', 'template': 'codex'})
            config_path = data / 'ai.json'
            config_path.write_text(json.dumps(config), encoding='utf-8')

            apply_instance_config(config_path, data, ROOT)
            self.assertIn('agent-closed', {p['id'] for p in json.loads(pane_file.read_text(encoding='utf-8'))})

            settings_path = data / 'settings.json'
            settings = json.loads(settings_path.read_text(encoding='utf-8'))
            settings['workspaces'][-1]['layout'].update(auto_tile(['agent-placed']))
            settings_path.write_text(json.dumps(settings), encoding='utf-8')
            apply_instance_config(config_path, data, ROOT)

            saved = {p['id'] for p in json.loads(pane_file.read_text(encoding='utf-8'))}
            self.assertNotIn('agent-closed', saved)
            self.assertTrue({'agent-placed', 'agent-configured', 'agent-shell'} <= saved)
            spaces = json.loads(settings_path.read_text(encoding='utf-8'))['workspaces']
            self.assertEqual(spaces[-1]['layout'], auto_tile(['agent-placed']))

    def test_ai_config_preserves_existing_worker_tabs_and_custom_panes(self):
        config = ROOT / 'ai.json'
        workers = [f'c{i}' for i in range(1, 9)]
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            data = Path(directory)
            (data / 'panes.json').write_text(json.dumps([
                {'id': 'custom', 'title': 'Custom', 'role': 'custom', 'command': ['cmd.exe'], 'cwd': str(data)},
            ]), encoding='utf-8')
            settings_path = data / 'settings.json'
            apply_instance_config(config, data, ROOT)
            fresh = json.loads(settings_path.read_text(encoding='utf-8'))
            self.assertEqual([s['name'] for s in fresh['workspaces']], ['Consoles', 'Orchestrators', 'Codex'])
            self.assertEqual(fresh['workspaces'][1]['layout'], auto_tile(['claude', 'agy', 'codex', 'orch']))
            self.assertEqual(fresh['workspaces'][2]['layout'], auto_tile(workers))
            panes = json.loads((data / 'panes.json').read_text(encoding='utf-8'))
            orch = next(pane for pane in panes if pane['id'] == 'orch')
            self.assertEqual(Path(orch['cwd']), ROOT.parent / 'orch-workflow')
            system_root = Path(os.environ.get('SystemRoot', r'C:\Windows'))
            cmd = os.environ.get('COMSPEC') or str(system_root / 'System32' / 'cmd.exe')
            self.assertEqual(orch['command'], [cmd, '/d', '/c', '.\\start.bat'])
            self.assertFalse(orch['autoStart'])

            custom = auto_tile(['custom'])
            existing_tabs = [
                {'id': 'first', 'name': 'Codex Workers 1', 'layout': auto_tile(workers[:4])},
                {'id': 'second', 'name': 'Codex Workers 2', 'layout': {**auto_tile(workers[4:]), **custom}},
                {'id': 'notes', 'name': 'Notes', 'layout': {}},
            ]
            settings_path.write_text(json.dumps({'activeWorkspaceId': 'second', 'workspaces': existing_tabs}),
                                     encoding='utf-8')
            apply_instance_config(config, data, ROOT)
            saved = json.loads(settings_path.read_text(encoding='utf-8'))
            self.assertEqual([s['name'] for s in saved['workspaces']], [
                'Consoles', 'Orchestrators', 'Codex', 'Codex Workers 1', 'Codex Workers 2', 'Notes',
            ])
            self.assertEqual(saved['activeWorkspaceId'], 'second')
            self.assertEqual(saved['workspaces'][2]['layout'], auto_tile(workers))
            self.assertEqual(saved['workspaces'][3:], existing_tabs)

            apply_instance_config(config, data, ROOT)
            self.assertEqual(json.loads(settings_path.read_text(encoding='utf-8')), saved)
