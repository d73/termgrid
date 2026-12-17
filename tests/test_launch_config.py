"""Launch selections must use the same parsed layout as the runtime."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry, paths
from backend.layout_config import load_layout, load_layout_identity
from tests._test_paths import ROOT, TEMP


class LaunchConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))
        self.defaults = self.root / 'config' / 'default.template.jsonc'
        self.defaults.parent.mkdir()
        self.defaults.write_text(
            '// This fixture is JSONC.\n{\n'
            '  "min_port": 8791, "max_port": 8800,\n'
            '  "settings": {"fontSize": 17, "theme": "system",},\n}\n',
            encoding="utf-8",
        )
        self.catalog = self.root / "templates.jsonc"
        self.catalog.write_text('{"pane_templates": {}}', encoding="utf-8")
        self.path = self.root / "selected.jsonc"
        self.definition = {'profile': 'generic', 'template_file': self.catalog.name,
                           'workspaces': [{'workspace': 'Workspace', 'panes': []}]}
        self.enterContext(patch.object(launch_entry, "app_root", return_value=self.root))
        self.enterContext(patch.object(paths, 'app_root', return_value=self.root))

    def write_layout(self):
        self.path.write_text("/* Main layout */\n" + json.dumps(self.definition), encoding="utf-8-sig")

    def test_profile_defaults_apply_without_existing_instance_state(self):
        self.definition["settings"] = {"theme": "dark"}
        self.write_layout()
        env = {}
        layout = launch_entry.apply_config(self.path, env)
        self.assertNotIn('TERMGRID_PORT', env)
        self.assertEqual(self.root / "data" / "generic", Path(env["TERMGRID_DATA_DIR"]))
        self.assertEqual("dark", layout.settings["theme"])
        self.assertEqual(17, layout.settings["fontSize"])
        self.assertFalse((self.root / "data").exists())

    def test_missing_external_json_path_is_not_redirected(self):
        external = self.root / "external"
        external.mkdir()
        missing = external / "generic.json"
        missing.with_suffix(".jsonc").write_text(json.dumps(self.definition), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"generic\.json:"):
            launch_entry.apply_config(missing, {})

    def test_implicit_start_selects_the_shipped_default_layout(self):
        legacy = self.root / "generic.json"
        legacy.write_text(json.dumps(self.definition | {"port": 8701}), encoding="utf-8")
        current = self.root / 'config/default.jsonc'
        current.write_text(json.dumps(self.definition | {"port": 8702, "template_file": "../templates.jsonc"}), encoding="utf-8")
        with (patch.dict(os.environ, {}, clear=True), patch.dict("sys.modules", {"backend.launcher": None})):
            self.assertEqual(0, launch_entry.main(["--validate"]))
            self.assertEqual(str(current), os.environ["TERMGRID_INSTANCE_CONFIG"])

    def test_explicit_profile_overrides_inherited_process_environment(self):
        self.definition.update(profile='custom', port=8793)
        self.write_layout()
        env = {"TERMGRID_PROFILE": "generic", "TERMGRID_PORT": "1234", "TERMGRID_DATA_DIR": "wrong"}
        launch_entry.apply_config(self.path, env)
        self.assertEqual("custom", env["TERMGRID_PROFILE"])
        self.assertEqual("8793", env["TERMGRID_PORT"])
        self.assertEqual(self.root / 'data' / 'custom', Path(env['TERMGRID_DATA_DIR']))
        self.assertEqual(self.path, Path(env["TERMGRID_INSTANCE_CONFIG"]))

    def test_legacy_layout_data_directory_is_unknown(self):
        self.definition['data_dir'] = 'previous data'
        self.write_layout()
        with self.assertRaisesRegex(ValueError, r":\d+:\d+: data_dir: unknown field 'data_dir'") as raised:
            launch_entry.apply_config(self.path, {})
        self.assertIn(str(self.path), str(raised.exception))

    def test_bad_catalog_exits_one_without_importing_launcher(self):
        self.write_layout()
        self.catalog.write_text('{\n  "pane_templates": ,\n}', encoding="utf-8")
        diagnostic = self.root / "diagnostic.txt"
        with (patch.dict(os.environ, {"TERMGRID_VALIDATION_FILE": str(diagnostic)}),
              patch.dict("sys.modules", {"backend.launcher": None})):
            self.assertEqual(1, launch_entry.main(["--config", str(self.path), "--validate"]))
        lines = diagnostic.read_text(encoding="utf-16").splitlines()
        self.assertTrue(lines[0].endswith(":"))
        self.assertIn(str(self.path), "".join(line.lstrip("\t") for line in lines))
        self.assertTrue(any(line.startswith(f"\t{self.catalog}:2:") for line in lines))
        self.assertTrue(any(line.startswith("\tselected by 'template_file' field at ") for line in lines))

    def test_invalid_explicit_path_reports_only_selected_layout(self):
        old = self.root / "dchatroom.jsonc"
        current = paths.layouts_dir(self.root) / old.name
        current.parent.mkdir()
        old.touch()
        current.touch()
        diagnostic = self.root / "diagnostic.txt"
        stderr = StringIO()
        with (patch.dict(os.environ, {"TERMGRID_VALIDATION_FILE": str(diagnostic)}),
              redirect_stderr(stderr),
              patch("backend.launcher.main") as launch,
              patch("backend.startup_hook.run_startup_hook") as hook):
            self.assertEqual(1, launch_entry.main(["--config", str(old), "--validate"]))
        self.assertEqual(stderr.getvalue().splitlines(), diagnostic.read_text(encoding="utf-16").splitlines())
        self.assertIn(str(old), stderr.getvalue())
        self.assertNotIn(str(current), stderr.getvalue())
        hook.assert_not_called()
        launch.assert_not_called()
        self.assertFalse((self.root / "data").exists())

    def test_invalid_personal_default_blocks_implicit_launch_and_names_the_file(self):
        shipped = paths.shipped_default_layout(self.root)
        shipped.write_text(json.dumps({"workspaces": [{"workspace": "Shipped", "panes": []}]}))
        personal = paths.personal_default_layout(self.root)
        personal.parent.mkdir()
        payload = (
            b'{"profile": "default", "startup_cmd": "a shell command", '
            b'"workspaces": [{"workspace": "User", "panes": []}]}'
        )
        personal.write_bytes(payload)
        stderr = StringIO()
        with (patch.dict(os.environ, {}, clear=True), redirect_stderr(stderr),
              patch("backend.launcher.main") as launch):
            self.assertEqual(1, launch_entry.main(["--validate"]))
            self.assertEqual(0, launch_entry.main(["--validate", "--config", str(shipped)]))
        self.assertIn(str(personal), stderr.getvalue())
        self.assertIn("expected an array", stderr.getvalue())
        self.assertEqual(payload, personal.read_bytes())
        launch.assert_not_called()

    def test_long_layout_and_catalog_paths_wrap_without_losing_characters(self):
        nested = self.root / ("directory " * 10 + "x" * 50)
        nested.mkdir()
        self.path = nested / "selected.jsonc"
        self.catalog = nested / "templates.jsonc"
        self.write_layout()
        self.catalog.write_text('{"pane_templates": ,}', encoding="utf-8")
        diagnostic = self.root / "diagnostic.txt"
        stderr = StringIO()
        with patch.dict(os.environ, {"TERMGRID_VALIDATION_FILE": str(diagnostic)}), redirect_stderr(stderr):
            self.assertEqual(1, launch_entry.main(["--config", str(self.path), "--validate"]))
        lines = diagnostic.read_text(encoding="utf-16").splitlines()
        self.assertEqual(stderr.getvalue().splitlines(), lines)
        self.assertEqual(lines[0], "TermGrid configuration failed:")
        self.assertTrue(all(line.startswith("\t") and len(line) < 120 for line in lines[1:]))
        details = "".join(line[1:] for line in lines[1:])
        self.assertIn(f"Layout: {self.path}", details)
        self.assertIn(f"{self.catalog}:1:", details)
        self.assertIn(f"selected by 'template_file' field at {self.path}:2:", details)

    def test_invalid_defaults_reports_file_and_line(self):
        self.write_layout()
        for invalid in ('{"profiles": ,}', '{"profiles": {}, "settings": []}'):
            with self.subTest(invalid=invalid):
                self.defaults.write_text(f'// Shared defaults\n{invalid}', encoding="utf-8-sig")
                with self.assertRaisesRegex(ValueError, r'default\.template\.jsonc:2:'):
                    launch_entry.apply_config(self.path, {})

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
                self.assertIn(diagnostic, "".join(line.lstrip("\t") for line in message.splitlines()))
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


class LayoutVariableValidationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))
        shutil.copytree(ROOT / "backend", self.root / "backend", ignore=shutil.ignore_patterns("__pycache__"))
        defaults = self.root / "config" / "default.template.jsonc"
        defaults.parent.mkdir()
        defaults.write_text('{"min_port":8791,"max_port":8800,"settings":{}}', encoding="utf-8")

    def profile_fixture(self, name):
        directory = self.root / "config" / name
        directory.mkdir()
        catalog = directory / "config.jsonc"
        catalog.write_text('{"pane_templates":{}}', encoding="utf-8")
        hook = directory / "sync_instructions.py"
        hook.write_text('raise AssertionError("validation must not run startup_cmd")', encoding="utf-8")
        return directory / "start.jsonc", catalog, hook, {
            "assets_dir": "${APP}/config/" + name,
            "catalog_base": "${assets_dir}",
            "config_file": "${catalog_base}/config.jsonc",
            "startup_cmd": ["./data/.venv/Scripts/python.exe", "${assets_dir}/sync_instructions.py"],
            "workspaces": [{"workspace": "Fixture", "panes": []}],
        }

    def validate(self, path):
        before = {file: (file.read_bytes(), file.stat().st_mtime_ns)
                  for file in self.root.rglob("*") if file.is_file()}
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("TERMGRID_")}
        result = subprocess.run(
            [sys.executable, "-B", "-m", "backend.launch_entry", "--validate", "--config", str(path)],
            cwd=self.root, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(before, {file: (file.read_bytes(), file.stat().st_mtime_ns)
                                  for file in self.root.rglob("*") if file.is_file()})
        self.assertFalse((self.root / "data").exists())
        return result

    def test_both_profile_folders_select_their_adjacent_catalog_and_exact_hook_arguments(self):
        for name in ("dChatroom", "dChatroom - 4 Leaders"):
            with self.subTest(name=name):
                path, catalog, hook, raw = self.profile_fixture(name)
                raw.update(profile_name="profile-fixture", profile="${profile_name}")
                path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
                result = self.validate(path)
                self.assertEqual(result.returncode, 0, result.stderr)
                layout = load_layout(path, root=self.root)
                self.assertEqual(layout.catalog.path, catalog)
                self.assertEqual(
                    layout.startup_cmd,
                    ("./data/.venv/Scripts/python.exe", str(self.root) + f"/config/{name}/{hook.name}"),
                )
                with patch("backend.layout_config.app_root", return_value=self.root):
                    self.assertEqual(load_layout_identity(path), (path, "profile-fixture"))

    def test_invalid_layout_variables_fail_with_a_source_location_and_no_writes(self):
        path, catalog, _, raw = self.profile_fixture("dChatroom - 4 Leaders")
        cases = (
            ({"startup_cdm": ["ignored"]}, "startup_cdm: unknown field"),
            ({"assets_dir": 42}, "assets_dir: expected nonempty text"),
            ({"assets_dir": "${catalog_base}"}, "circular variable reference"),
            ({"startup_cmd": ["${MISSING_LAYOUT_FIXTURE_VALUE}"]}, "startup_cmd.0: unknown variable"),
            ({"template_file": "./config.jsonc"}, "config_file and template_file cannot both be set"),
            ({"startup_cmd": ["${APP}"], "APP": "reserved"}, "invalid or reserved layout variable name"),
        )
        for changes, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic):
                path.write_text(json.dumps(raw | changes, indent=2), encoding="utf-8")
                result = self.validate(path)
                self.assertEqual(result.returncode, 1)
                # The temporary path length determines where the CLI wraps the diagnostic.
                message = result.stderr.replace("\n\t", "")
                self.assertIn(diagnostic, message)
                self.assertRegex(message, r"start\.jsonc:\d+:\d+:")

        path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        catalog.write_text('{"variables":{"assets_dir":"collision"},"pane_templates":{}}', encoding="utf-8")
        result = self.validate(path)
        self.assertEqual(result.returncode, 1)
        message = result.stderr.replace("\n\t", "")
        self.assertIn("layout variable 'assets_dir' also exists in the selected catalog", message)
        self.assertRegex(message, r"start\.jsonc:2:\d+:")
