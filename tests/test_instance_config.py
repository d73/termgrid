import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.default_panes import make_default_panes
from backend.instance_config import apply_instance_config, auto_tile, command_arguments, expand_config
from backend.launch_entry import apply_config

ROOT = Path(__file__).resolve().parent.parent


class InstanceConfigTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict('os.environ', {'TERMGRID_AGENTCHATTR_DIR': str(ROOT)})
        environment.start()
        self.addCleanup(environment.stop)

    def test_simplified_config_matches_legacy(self):
        compact = json.loads((ROOT / 'ai-config.json').read_text())
        compact.pop('consoles')
        compact['workspaces'].pop(0)
        legacy = json.loads((ROOT / 'tests/fixtures/ai-config-legacy.json').read_text())
        self.assertEqual(expand_config(compact), expand_config(legacy))

    def test_compact_defaults_can_be_overridden(self):
        config = json.loads((ROOT / 'ai-config.json').read_text())
        config.pop('consoles')
        config['workspaces'].pop(0)
        config['agents'][0].update({'command': '"my tool" --flag "two words"', 'autoStart': False})
        config['launcher'] = {'startSupportServices': False}
        panes, _ = expand_config(config)
        self.assertFalse(panes[0]['startSupportServices'])
        self.assertEqual(panes[1]['command'], ['my tool', '--flag', 'two words'])
        self.assertFalse(panes[1]['autoStart'])

    def test_automatic_tiling_matches_browser_for_all_supported_counts(self):
        script = '''import { autoRetile } from './static/grid.js';
const result = [];
for (let n = 0; n <= 32; n++) {
  const layout = Object.fromEntries(Array.from({length:n}, (_, i) => [`p${i}`, {x:0, y:i, w:3, h:3}]));
  result.push(autoRetile(layout));
}
console.log(JSON.stringify(result));'''
        browser = json.loads(subprocess.check_output(['node', '--input-type=module', '-e', script], cwd=ROOT, text=True))
        self.assertEqual(browser, [auto_tile([f'p{i}' for i in range(n)]) for n in range(33)])

    def test_command_string_preserves_quoted_arguments_without_shell(self):
        self.assertEqual(command_arguments('"tool path" --label "two words" & other'),
                         ['tool path', '--label', 'two words', '&', 'other'])
        config = json.loads((ROOT / 'tests/fixtures/ai-config-templates.json').read_text())
        config['templates']['agent']['command'] = '${AGENT_LAUNCHER} ${type} --label ${title} --name ${id}'
        panes, _ = expand_config(config)
        self.assertEqual(panes[1]['command'][1:], ['claude', '--label', 'Claude', '--name', 'claude'])

    def test_templates_and_grid_reject_invalid_input(self):
        config = json.loads((ROOT / 'tests/fixtures/ai-config-templates.json').read_text())
        config['templates']['agent']['extends'] = 'codex'
        with self.assertRaises(ValueError):
            expand_config(config)

    def test_template_overrides_and_grid_placement(self):
        config = json.loads((ROOT / 'tests/fixtures/ai-config-templates.json').read_text())
        config['panes'].append({'template': 'codex', 'id': 'extra', 'title': 'Custom', 'autoStart': False})
        config['workspaces'].append({'name': 'Extra', 'grid': [['extra']]})
        panes, spaces = expand_config(config)
        pane = panes[-1]
        self.assertEqual(pane['command'][-3:], ['--', '--no-daemon', '--approve-for-me'])
        self.assertEqual(pane['command'][3:6], ['Custom', '--name', 'extra'])
        self.assertFalse(pane['autoStart'])
        self.assertEqual(spaces[-1]['layout']['extra'], {'x': 0, 'y': 0, 'w': 12, 'h': 12})
        config = json.loads((ROOT / 'ai-config.json').read_text())
        config['workspaces'][1]['panes'] = ['c1', 'c1']
        with self.assertRaises(ValueError):
            expand_config(config)

    def test_config_controls_every_start_and_preserves_unrelated_state(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            panes = make_default_panes(ROOT)
            panes.append({'id': 'extra', 'title': 'Extra', 'role': 'shell', 'command': ['cmd'], 'cwd': directory})
            settings = {'version': 1, 'theme': 'night', 'workspaces': [{'id': 'orch', 'name': 'Orchestrators', 'layout': {'claude': {}, 'agy': {}}}, {'id': 'old', 'name': 'Codex Workers', 'layout': {'codex-1': {}, 'codex-2': {}}}, {'id': 'other', 'name': 'Other', 'layout': {'extra': {'x': 0, 'y': 0, 'w': 6, 'h': 6}}}], 'activeWorkspaceId': 'old'}
            (data / 'panes.json').write_text(json.dumps(panes))
            (data / 'settings.json').write_text(json.dumps(settings))
            apply_instance_config(ROOT / 'ai-config.json', data, ROOT)
            actual = json.loads((data / 'settings.json').read_text())
            saved = json.loads((data / 'panes.json').read_text())
            self.assertEqual([s['name'] for s in actual['workspaces'][:4]], ['Consoles', 'Orchestrators', 'Codex Workers 1', 'Codex Workers 2'])
            self.assertEqual(list(actual['workspaces'][0]['layout']), ['cmd', 'powershell'])
            self.assertFalse(any(p['id'] == 'launcher' for p in saved))
            self.assertEqual([p['shellType'] for p in saved if p['id'] in ('cmd', 'powershell')], ['cmd', 'powershell'])
            self.assertEqual(actual['theme'], 'night')
            self.assertEqual(actual['activeWorkspaceId'], 'old')
            self.assertEqual(next(s for s in actual['workspaces'] if s['id'] == 'other'), settings['workspaces'][2])
            self.assertIn('extra', [p['id'] for p in saved])
            self.assertEqual([len(s['layout']) for s in actual['workspaces'] if s['name'].startswith('Codex Workers')], [4, 4])
            self.assertEqual(sum(p['role'] == 'codex' for p in saved), 8)
            first = next(s for s in actual['workspaces'] if s['id'] == 'old')
            first['layout']['codex-1']['w'] = 1
            (data / 'settings.json').write_text(json.dumps(actual))
            apply_instance_config(ROOT / 'ai-config.json', data, ROOT)
            restored = json.loads((data / 'settings.json').read_text())
            self.assertEqual(next(s for s in restored['workspaces'] if s['id'] == 'old')['layout']['codex-1']['w'], 6)
            self.assertEqual(sum(p['role'] == 'codex' for p in json.loads((data / 'panes.json').read_text())), 8)
            self.assertEqual(sum(p['id'] in ('cmd', 'powershell') for p in json.loads((data / 'panes.json').read_text())), 2)

    def test_invalid_config_does_not_change_saved_files(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'panes.json').write_text(json.dumps(make_default_panes(ROOT)))
            (data / 'settings.json').write_text(json.dumps({'workspaces': []}))
            config = json.loads((ROOT / 'ai-config.json').read_text())
            config['workspaces'][0]['panes'] = ['claude', 'claude']
            config_path = data / 'bad.json'
            config_path.write_text(json.dumps(config))
            before = (data / 'panes.json').read_bytes(), (data / 'settings.json').read_bytes()
            with self.assertRaises(ValueError):
                apply_instance_config(config_path, data, ROOT)
            self.assertEqual(before, ((data / 'panes.json').read_bytes(), (data / 'settings.json').read_bytes()))

    def test_unrelated_pane_in_configured_tab_gets_preserved_tab(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            panes = make_default_panes(ROOT)
            panes.append({'id': 'extra', 'title': 'Extra', 'role': 'shell', 'command': ['cmd'], 'cwd': directory})
            (data / 'panes.json').write_text(json.dumps(panes))
            (data / 'settings.json').write_text(json.dumps({'workspaces': [{'name': 'Codex Workers', 'id': 'old', 'layout': {'codex-1': {}, 'extra': {'x': 0, 'y': 0, 'w': 6, 'h': 6}}}]}))
            apply_instance_config(ROOT / 'ai-config.json', data, ROOT)
            spaces = json.loads((data / 'settings.json').read_text())['workspaces']
            preserved = next(s for s in spaces if s['name'] == 'Codex Workers 1 (preserved)')
            self.assertEqual(list(preserved['layout']), ['extra'])

    def test_config_path_passes_to_server(self):
        env = {'TERMGRID_AI_PORT': '1111', 'TERMGRID_AI_DATA_DIR': 'wrong'}
        apply_config(ROOT / 'ai-config.json', env)
        self.assertEqual(env['TERMGRID_INSTANCE_CONFIG'], str((ROOT / 'ai-config.json').resolve()))
        self.assertEqual(env['TERMGRID_PORT'], '8791')
        self.assertEqual(Path(env['TERMGRID_DATA_DIR']), ROOT / 'data')

    def test_portable_config_uses_bundled_wrapper_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'panes.json').write_text(json.dumps(make_default_panes(ROOT)))
            (data / 'settings.json').write_text(json.dumps({'workspaces': []}))
            apply_instance_config(ROOT / 'ai-config.json', data, ROOT, portable=True)
            panes = json.loads((data / 'panes.json').read_text())
            codex = next(p for p in panes if p['role'] == 'codex')
            self.assertEqual(codex['command'][0], str(ROOT / '_bootstrap' / 'python.exe'))
            self.assertEqual(codex['command'][1], str(ROOT / '_bootstrap' / 'wrapper_runner.py'))


class InstanceStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_ai_server_loads_configured_panes(self):
        from backend import service
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'panes.json').write_text(json.dumps(make_default_panes(ROOT)))
            (data / 'settings.json').write_text(json.dumps({'version': 1, 'workspaces': []}))
            env = {'TERMGRID_PROFILE': 'ai', 'TERMGRID_INSTANCE_CONFIG': str(ROOT / 'ai-config.json'), 'TERMGRID_AGENTCHATTR_DIR': str(ROOT)}
            with patch.object(service, 'DATA', data), patch.dict('os.environ', env), patch.object(service, 'start_automatic', new_callable=AsyncMock):
                async with service.lifespan(service.app):
                    self.assertEqual(sum(p.definition.get('role') == 'codex' for p in service.PANES.values()), 8)
                    self.assertEqual([len(w['layout']) for w in service.settings_load()['workspaces']], [2, 2, 4, 4])


if __name__ == '__main__':
    unittest.main()
