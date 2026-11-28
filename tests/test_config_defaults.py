import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config_defaults
from backend.instance_config import apply_instance_config, expand_config
from backend.launch_entry import apply_config


class ConfigDefaultsTests(unittest.TestCase):
    def test_profile_files_use_explicit_port_and_app_relative_data(self):
        root = config_defaults.app_root()
        for name, port, folder in [('generic', '8792', root / 'data' / 'generic'), ('ai', '8791', root / 'data')]:
            env = {}
            apply_config(root / f'{name}.json', env)
            self.assertEqual(env['TERMGRID_PORT'], port)
            self.assertEqual(env['TERMGRID_DATA_DIR'], str(folder))

    def test_general_templates_preserve_spaces_and_bridge_override(self):
        config = {'profile': 'ai', 'pane_templates': {
            'worker': {'executable': r'C:\Program Files\worker.exe',
                       'args': '--label "${title}" --name "${id}"', 'ptyBridge': True},
            'direct': {'installed_agent': 'codex'}},
            'panes': [{'id': 'cmd', 'shell': 'cmd'},
                      {'template': 'worker', 'ids': ['c1'], 'title': 'One worker'},
                      {'template': 'direct', 'ids': ['c2']}],
            'workspaces': [{'name': 'One', 'panes': ['cmd', 'c1', 'c2']}]}
        panes, _ = expand_config(config)
        by_id = {p['id']: p for p in panes}
        self.assertEqual(by_id['c1']['command'][1:], ['--label', 'One worker', '--name', 'c1'])
        self.assertTrue(by_id['c1']['ptyBridge'])
        self.assertFalse(by_id['c2']['ptyBridge'])
        self.assertFalse(by_id['cmd']['ptyBridge'])
        config['pane_templates']['worker']['args'] = ['--label', '${title}', '--name', '${id}']
        self.assertEqual(expand_config(config)[0][1]['command'], by_id['c1']['command'])

    def test_ai_config_builds_same_panes_on_repeated_application(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'app'
            data = root / 'data'
            data.mkdir(parents=True)
            (data / 'panes.json').write_text('[]')
            (data / 'settings.json').write_text('{"version": 1, "workspaces": []}')
            config = config_defaults.app_root() / 'ai.json'
            apply_instance_config(config, data, root, portable=True)
            first = {p.name: p.read_bytes() for p in data.iterdir()}
            apply_instance_config(config, data, root, portable=True)
            self.assertEqual(first, {p.name: p.read_bytes() for p in data.iterdir()})
            panes = json.loads((data / 'panes.json').read_text())
            self.assertEqual(len(panes), 14)
            pane_ids = {pane['id'] for pane in panes}
            self.assertIn('codex', pane_ids)
            self.assertIn('orch', pane_ids)
            self.assertEqual(len(json.loads((data / 'settings.json').read_text())['workspaces']), 3)

    def test_old_config_fields_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'old.json'
            path.write_text(json.dumps({'profile': 'ai', 'agents': [], 'workspaces': []}))
            with self.assertRaisesRegex(ValueError, 'Invalid configuration fields'):
                apply_config(path, {})

    def test_missing_defaults_report_path(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config_defaults, 'app_root', return_value=Path(directory)):
            with self.assertRaisesRegex(ValueError, 'default-configs.json'):
                config_defaults.load_defaults()
