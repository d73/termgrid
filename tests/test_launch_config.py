"""Launch selections must use the same parsed layout as the runtime."""

import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import launch_entry
from tests._test_paths import TEMP


class LaunchConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))
        shutil.copy2(launch_entry.app_root() / "default-configs.json", self.root)
        self.catalog = self.root / "templates.jsonc"
        self.catalog.write_text('{"pane_templates": {}}', encoding="utf-8")
        self.path = self.root / "selected.jsonc"
        self.definition = {"profile": "generic", "workspaces": [{"workspace": "Workspace", "panes": []}]}
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))

    def write_layout(self):
        self.path.write_text("/* Main layout */\n" + json.dumps(self.definition), encoding="utf-8-sig")

    def test_profile_defaults_apply_without_existing_instance_state(self):
        self.write_layout()
        env = {}
        launch_entry.apply_config(self.path, env)
        self.assertEqual("8792", env["TERMGRID_PORT"])
        self.assertEqual(self.root / "data" / "generic", Path(env["TERMGRID_DATA_DIR"]))
        self.assertFalse((self.root / "data").exists())

    def test_explicit_profile_overrides_inherited_process_environment(self):
        self.definition.update(profile="custom", port=8793, data_dir="working dir")
        self.write_layout()
        env = {"TERMGRID_PROFILE": "generic", "TERMGRID_PORT": "1234", "TERMGRID_DATA_DIR": "wrong"}
        launch_entry.apply_config(self.path, env)
        self.assertEqual("custom", env["TERMGRID_PROFILE"])
        self.assertEqual("8793", env["TERMGRID_PORT"])
        self.assertEqual(self.root / "working dir", Path(env["TERMGRID_DATA_DIR"]))
        self.assertEqual(self.path, Path(env["TERMGRID_INSTANCE_CONFIG"]))

    def test_bad_catalog_exits_one_without_importing_launcher(self):
        self.write_layout()
        self.catalog.write_text('{\n  "pane_templates": ,\n}', encoding="utf-8")
        diagnostic = self.root / "diagnostic.txt"
        with (patch.dict(os.environ, {"TERMGRID_VALIDATION_FILE": str(diagnostic)}),
              patch.dict("sys.modules", {"backend.launcher": None})):
            self.assertEqual(1, launch_entry.main(["--config", str(self.path), "--validate"]))
        self.assertIn(f"{self.catalog}:2:", diagnostic.read_text(encoding="utf-16"))

    def test_unavailable_pane_requirements_prevent_the_whole_layout_from_starting(self):
        executable = self.root / "fixture.exe"
        executable.touch()
        self.definition["workspaces"][0]["panes"] = ["available", "unavailable"]
        self.write_layout()
        recipes = {
            "available": {"executable": str(executable), "cwd": str(self.root)},
            "unavailable": {"executable": str(executable), "cwd": str(self.root / "absent directory")},
        }
        for changes, diagnostic in (
            ({}, "working directory does not exist"),
            ({"cwd": str(self.root), "executable": {"findOnPath": ["absent-termgrid-shell.exe"]}},
             "executable not found"),
        ):
            with self.subTest(diagnostic=diagnostic):
                recipes["unavailable"].update(changes)
                self.catalog.write_text(json.dumps({"pane_templates": recipes}, indent=2), encoding="utf-8")
                with (patch("backend.error_report.report") as report,
                      patch.dict("sys.modules", {"backend.launcher": None})):
                    self.assertEqual(1, launch_entry.main(["--config", str(self.path)]))
                message = report.call_args.args[0]
                self.assertIn(diagnostic, message)
                self.assertIn(str(self.catalog), message)

    def test_invalid_port_leaves_environment_unchanged(self):
        self.definition["port"] = True
        self.write_layout()
        env = {"TERMGRID_PORT": "1234"}
        with self.assertRaisesRegex(ValueError, "port"):
            launch_entry.apply_config(self.path, env)
        self.assertEqual({"TERMGRID_PORT": "1234"}, env)

    def test_background_lifetime_is_selected_per_layout(self):
        self.write_layout()
        env = {"TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER": "1"}
        launch_entry.apply_config(self.path, env)
        self.assertEqual("0", env["TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER"])
        self.definition["keep_running_without_browser"] = True
        self.write_layout()
        launch_entry.apply_config(self.path, env)
        self.assertEqual("1", env["TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER"])
