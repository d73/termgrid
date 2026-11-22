import json
import tempfile
import unittest
from pathlib import Path

from termgrid.launch_entry import apply_config


class LaunchConfigTests(unittest.TestCase):
    def test_worker_option_is_opt_in_and_ai_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ai.json'
            path.write_text(json.dumps({'profile': 'ai', 'port': 8791, 'data_dir': 'data', 'codex_workers': 8}))
            env = {}
            apply_config(path, env)
            self.assertEqual(env['TERMGRID_CODEX_WORKERS'], '8')
            path.write_text(json.dumps({'profile': 'generic', 'port': 8792, 'data_dir': 'data', 'codex_workers': 8}))
            with self.assertRaises(ValueError):
                apply_config(path, env)

    def test_profile_isolation_and_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps({"profile": "ai", "port": 8791, "data_dir": "data"}))
            env = {"TERMGRID_PROFILE": "generic", "TERMGRID_PORT": "1234", "TERMGRID_DATA_DIR": "wrong"}
            apply_config(path, env)
            self.assertEqual(env["TERMGRID_PORT"], "8791")
            self.assertEqual(env["TERMGRID_DATA_DIR"], str(Path(directory) / "data"))
            env.update(TERMGRID_AI_PORT="9876", TERMGRID_AI_DATA_DIR="custom")
            apply_config(path, env)
            self.assertEqual(env["TERMGRID_PORT"], "9876")
            self.assertEqual(env["TERMGRID_DATA_DIR"], "custom")

    def test_invalid_configuration_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            for config in ({"profile": "ai", "port": True, "data_dir": "data"}, {"profile": "other", "port": 1, "data_dir": "data"}, {}):
                path.write_text(json.dumps(config))
                with self.assertRaises(ValueError):
                    apply_config(path, {})


if __name__ == "__main__":
    unittest.main()
