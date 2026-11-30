import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config_defaults, paths
from backend.jsonc import Document
from backend.layout_config import load_layout
from tests._test_paths import TEMP


ROOT = config_defaults.app_root()


class ConfigDefaultsTests(unittest.TestCase):
    def test_shipped_config_profiles_have_distinct_paths_and_ports(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            folder = Path(directory)
            root = folder / "termgrid"
            root.mkdir()
            for name in ("ai.jsonc", "generic.jsonc", "derek.jsonc", "templates.jsonc", "default-configs.jsonc"):
                shutil.copy2(ROOT / name, root / name)

            # Generic uses the same catalog even when no optional integration is installed.
            generic = load_layout(root / "generic.jsonc", root=root)
            self.assertEqual([], generic.panes)
            self.assertEqual("Workspace", generic.workspaces[0]["name"])
            self.assertEqual({"cmd", "powershell", "other"}, {
                item["id"] for item in generic.catalog.metadata if item["kind"] == "shell"
            })

            integration = folder / "agentchattr"
            python = integration / ".venv" / "Scripts" / "python.exe"
            python.parent.mkdir(parents=True)
            python.touch()
            for name in ("wrapper.py", "wrapper_pty.py", "pty_bridge.py", "pty_activity.py"):
                (integration / name).touch()
            # The shipped AI profile's catalog recipes are no longer present in this checkout.
            ai = Document(root / "ai.jsonc").root.value
            derek = load_layout(root / "derek.jsonc", root=root)
            self.assertEqual({8791, 8792, 8793}, {ai["port"], generic.port, derek.port})
            ai_data = Path(config_defaults.resolve_app_path(ai["data_dir"], root))
            self.assertEqual(3, len({ai_data, generic.data_dir, derek.data_dir}))
            self.assertEqual(13, len(derek.panes))
            self.assertEqual(["Consoles", "Orchestrators", "Workers"], [w["name"] for w in derek.workspaces])
            worker = next(pane for pane in derek.panes if pane["title"] == "c1")
            self.assertEqual(["prime"], worker["readyAfter"])
            self.assertIn("c1", worker["command"])
            self.assertEqual(str(python), worker["command"][0])
            (integration / "pty_bridge.py").unlink()
            with self.assertRaisesRegex(ValueError, r"templates\.jsonc:.*pty_bridge\.py"):
                load_layout(root / "derek.jsonc", root=root)

    def test_missing_defaults_report_path(self):
        with (tempfile.TemporaryDirectory(dir=TEMP) as directory,
              patch.object(config_defaults, "app_root", return_value=Path(directory))):
            with self.assertRaisesRegex(ValueError, r"default-configs\.jsonc"):
                config_defaults.load_defaults()

    def test_shared_defaults_prefers_jsonc_and_retains_legacy_fallback(self):
        with (tempfile.TemporaryDirectory(dir=TEMP) as directory,
              patch.object(config_defaults, "app_root", return_value=Path(directory))):
            root = Path(directory)
            legacy = root / "default-configs.json"
            legacy.write_text('{"profiles": {}, "settings": {"fontSize": 11}}', encoding="utf-8")
            self.assertEqual(11, config_defaults.load_defaults()["settings"]["fontSize"])
            current = root / "default-configs.jsonc"
            current.write_text('// Shared defaults\n{"profiles": {}, "settings": {"fontSize": 17,},}', encoding="utf-8-sig")
            self.assertEqual(17, config_defaults.load_defaults()["settings"]["fontSize"])

    def test_malformed_defaults_identify_source_position(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            current = root / "default-configs.jsonc"
            current.write_text('// Shared defaults\n{"profiles": }', encoding="utf-8")
            (root / "default-configs.json").write_text('{"profiles": {}, "settings": {}}', encoding="utf-8")
            with self.assertRaises(ValueError) as error:
                config_defaults.load_defaults(root)
            self.assertIn(f"{current}:2:14:", str(error.exception))

    def test_raw_profile_defaults_to_generic_after_retirement(self):
        with (tempfile.TemporaryDirectory(dir=TEMP) as directory,
              patch.dict(os.environ, clear=True),
              patch.object(paths, "app_root", return_value=Path(directory)),
              patch.object(config_defaults, "app_root", return_value=Path(directory))):
            root = Path(directory)
            shutil.copy2(ROOT / "default-configs.jsonc", root)
            self.assertEqual("generic", paths.configured_profile())
            self.assertEqual(8792, config_defaults.configured_port())
            self.assertEqual(root / "data" / "generic", paths.data_root())

            with patch.dict(os.environ, {"TERMGRID_PROFILE": "ai"}):
                self.assertEqual("ai", paths.configured_profile())
                self.assertEqual(8791, config_defaults.configured_port())

            (root / "ai.json").write_text("{}", encoding="utf-8")
            self.assertEqual("ai", paths.configured_profile())
            self.assertEqual(8791, config_defaults.configured_port())
