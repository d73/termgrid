import json
import tempfile
import unittest
from pathlib import Path

from backend.launch_entry import apply_config


class LaunchConfigTests(unittest.TestCase):
    def test_explicit_instance_values_override_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ai.json'
            path.write_text(json.dumps({'profile': 'ai', 'port': 8791, 'data_dir': 'data', 'panes': [], 'workspaces': []}))
            env = {'TERMGRID_PORT': '1234', 'TERMGRID_DATA_DIR': 'wrong'}
            apply_config(path, env)
            self.assertEqual(env['TERMGRID_PORT'], '8791')
            self.assertEqual(env['TERMGRID_DATA_DIR'], str(Path(directory) / 'data'))

    def test_invalid_configuration_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bad.json'
            for config in ({'profile': 'ai', 'port': True, 'data_dir': 'data', 'panes': [], 'workspaces': []},
                           {'profile': 'other', 'port': 1, 'data_dir': 'data', 'panes': [], 'workspaces': []}, {}):
                path.write_text(json.dumps(config))
                with self.assertRaises(ValueError):
                    apply_config(path, {})
