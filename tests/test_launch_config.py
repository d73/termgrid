import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config_defaults
from backend.launch_entry import apply_config

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


class LaunchConfigTests(unittest.TestCase):
    def test_default_instance_file_can_omit_port_and_data_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            defaults = config_defaults.app_root() / 'default-configs.json'
            (root / defaults.name).write_bytes(defaults.read_bytes())
            path = root / 'generic.json'
            path.write_text('{"profile":"generic","panes":[],"workspaces":[]}', encoding='utf-8-sig')
            env = {}
            with patch.object(config_defaults, 'app_root', return_value=root):
                apply_config(path, env)
            self.assertEqual(env['TERMGRID_PORT'], '8792')
            self.assertEqual(Path(env['TERMGRID_DATA_DIR']), root / 'data' / 'generic')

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

    def test_background_lifetime_is_opt_in_for_ai(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            path = Path(directory) / "instance.json"
            definition = {"profile": "ai", "panes": [], "workspaces": []}
            env = {"TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER": "1"}
            path.write_text(json.dumps(definition), encoding="utf-8")
            apply_config(path, env)
            self.assertEqual("0", env["TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER"])
            definition["keep_running_without_browser"] = True
            path.write_text(json.dumps(definition), encoding="utf-8")
            apply_config(path, env)
            self.assertEqual("1", env["TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER"])
            definition["profile"] = "generic"
            path.write_text(json.dumps(definition), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "can only be enabled for AI"):
                apply_config(path, env)
