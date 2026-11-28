import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config_defaults
from backend.layout_config import load_layout
from tests._test_paths import TEMP


ROOT = config_defaults.app_root()


class ConfigDefaultsTests(unittest.TestCase):
    def test_shipped_config_profiles_have_distinct_paths_and_ports(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            folder = Path(directory)
            root = folder / "termgrid"
            root.mkdir()
            for name in ("ai.json", "generic.json", "derek.jsonc", "templates.jsonc", "default-configs.json"):
                shutil.copy2(ROOT / name, root / name)

            # Generic uses the same catalog even when no optional integration is installed.
            generic = load_layout(root / "generic.json", root=root)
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
            orch = folder / "orch-workflow"
            orch.mkdir()
            (orch / "start.bat").touch()

            ai = load_layout(root / "ai.json", root=root)
            derek = load_layout(root / "derek.jsonc", root=root)
            self.assertEqual({8791, 8792, 8793}, {ai.port, generic.port, derek.port})
            self.assertEqual(3, len({ai.data_dir, generic.data_dir, derek.data_dir}))
            for layout, group, first_worker, orch_starts in (
                (ai, "Codex", "c1", False), (derek, "Workers", "Worker1", True),
            ):
                self.assertEqual(14, len(layout.panes))
                self.assertEqual(["Consoles", "Orchestrators", group], [w["name"] for w in layout.workspaces])
                panes = {pane["title"]: pane for pane in layout.panes}
                self.assertEqual(orch_starts, panes["orch"]["autoStart"])
                self.assertEqual(["codex"], panes[first_worker]["readyAfter"])
                self.assertIn(first_worker, panes[first_worker]["command"])
                self.assertEqual(str(python), panes[first_worker]["command"][0])
            (integration / "pty_bridge.py").unlink()
            with self.assertRaisesRegex(ValueError, r"templates\.jsonc:.*pty_bridge\.py"):
                load_layout(root / "derek.jsonc", root=root)

    def test_missing_defaults_report_path(self):
        with (tempfile.TemporaryDirectory(dir=TEMP) as directory,
              patch.object(config_defaults, "app_root", return_value=Path(directory))):
            with self.assertRaisesRegex(ValueError, "default-configs.json"):
                config_defaults.load_defaults()
