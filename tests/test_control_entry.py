import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import control_entry, launch_entry
from tests._test_paths import TEMP


class ControlEntryTests(unittest.TestCase):
    def test_config_applied_before_control_and_force_forwarded(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            path = Path(directory) / "ai.json"
            path.write_text(json.dumps({"profile": "ai", "port": 18888, "data_dir": "custom",
                                        "workspaces": [{"workspace": "Console", "panes": []}]}))
            (path.parent / "templates.jsonc").write_text('{"pane_templates": {}}', encoding="utf-8")
            observed = {}

            def control():
                observed.update(port=os.environ["TERMGRID_PORT"], data=os.environ["TERMGRID_DATA_DIR"], args=sys.argv[1:])
                return 0

            fake = types.ModuleType("backend.control")
            fake.main = control
            with patch.dict(os.environ, {"TERMGRID_PROFILE": "generic", "TERMGRID_PORT": "9999", "TERMGRID_DATA_DIR": "wrong"}, clear=True), patch.dict(sys.modules, {"backend.control": fake}), patch.object(sys, "argv", ["control_entry", str(path), "stop", "--force"]):
                self.assertEqual(control_entry.main(), 0)
            self.assertEqual(observed, {"port": "18888", "data": str(Path(directory) / "custom"), "args": ["stop", "--force"]})

    def test_old_shipped_path_resolves_only_when_explicit_file_is_absent(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            legacy = root / "generic.json"
            current = root / "generic.jsonc"
            layout = {"profile": "generic", "port": 18888, "workspaces": [{"workspace": "Console", "panes": []}]}
            (root / "default-configs.jsonc").write_text('{"profiles": {}, "settings": {}}', encoding="utf-8")
            (root / "templates.jsonc").write_text('{"pane_templates": {}}', encoding="utf-8")
            current.write_text(json.dumps(layout), encoding="utf-8")
            fake = types.ModuleType("backend.control")
            fake.main = lambda: 0
            with (patch.object(launch_entry, "app_root", return_value=root), patch.dict(os.environ, {}),
                  patch.dict(sys.modules, {"backend.control": fake})):
                with patch.object(sys, "argv", ["control_entry", str(legacy), "stop"]):
                    self.assertEqual(0, control_entry.main())
                self.assertEqual(str(current), os.environ["TERMGRID_INSTANCE_CONFIG"])
                legacy.write_text(json.dumps(layout), encoding="utf-8")
                with patch.object(sys, "argv", ["control_entry", str(legacy), "stop"]):
                    self.assertEqual(0, control_entry.main())
                self.assertEqual(str(legacy), os.environ["TERMGRID_INSTANCE_CONFIG"])

    def test_invalid_config_does_not_call_control(self):
        with patch.object(sys, "argv", ["control_entry", "missing-config.json", "stop"]):
            self.assertEqual(control_entry.main(), 1)


if __name__ == "__main__":
    unittest.main()
