import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from backend import launch_entry, path_migration
from backend.instance import Profile
from backend.path_migration import migrate_logs
from backend.paths import layouts_dir, logs_dir, runtime_log_path, select_layout
from tests._test_paths import ROOT, TEMP


class PathMigrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))

    def test_validation_leaves_legacy_layout_in_place_and_start_moves_its_bytes(self):
        old = self.root / "derek.jsonc"
        destination = layouts_dir(self.root) / old.name
        catalog = self.root / "config" / "legacy.jsonc"
        catalog.parent.mkdir()
        (catalog.parent / "default.jsonc").write_text('{"min_port": 8791, "max_port": 8800, "settings": {}}')
        catalog.write_text('{"pane_templates": {}}')
        payload = b'{"template_file": "./config/legacy.jsonc", "workspaces": [{"workspace": "Old", "panes": []}]}'
        old.write_bytes(payload)
        args = ["--config", "derek.jsonc"]

        with (patch.object(launch_entry, "app_root", return_value=self.root),
              patch.dict(os.environ, {}, clear=True),
              patch("backend.launcher.main", return_value=0) as launch):
            self.assertEqual(0, launch_entry.main([*args, "--validate"]))
            self.assertTrue(old.exists())
            self.assertFalse(destination.exists())
            self.assertEqual(0, launch_entry.main(args))

        layout = launch.call_args.args[0]
        self.assertEqual(destination, layout.path)
        self.assertEqual(catalog, layout.catalog.path)
        self.assertEqual(payload, destination.read_bytes())
        self.assertFalse(old.exists())
        self.assertIn(f"Moved {old} to {destination}", (logs_dir(self.root) / "launcher.log").read_text())

    def test_exists_and_absent_layout_cases(self):
        old = self.root / "default.jsonc"
        destination = layouts_dir(self.root) / old.name
        self.assertEqual(destination, select_layout(self.root, old, migrate=True))
        self.assertFalse(destination.parent.exists())
        destination.parent.mkdir(parents=True)
        old.write_text("old")
        destination.write_text("current")
        self.assertEqual(destination, select_layout(self.root, old, migrate=True))
        self.assertEqual("old", old.read_text())
        self.assertEqual("current", destination.read_text())
        log = (logs_dir(self.root) / "launcher.log").read_text()
        self.assertIn(f"Kept both {old} and {destination}", log)

    def test_only_shipped_layout_controls_match_an_old_instance(self):
        legacy = self.root / "derek.jsonc"
        current = layouts_dir(self.root) / legacy.name
        running = SimpleNamespace(layout=legacy)
        with (patch("backend.instance.locked", return_value=True),
              patch("backend.instance.live_records", return_value=[running])):
            profile = Profile(self.root, current, "fixture")
            with self.assertRaisesRegex(RuntimeError, "is in use by layout"):
                profile.find()
            self.assertIs(running, profile.find(allow_legacy_layout=True))
            external = Profile(self.root, self.root / "external" / legacy.name, "fixture")
            with self.assertRaisesRegex(RuntimeError, "is in use by layout"):
                external.find(allow_legacy_layout=True)
            running.layout = self.root / "external" / legacy.name
            with self.assertRaisesRegex(RuntimeError, "is in use by layout"):
                profile.find(allow_legacy_layout=True)

    def test_log_move_preserves_conflicting_files_and_reports_success_once(self):
        legacy = self.root / "debug.log"
        legacy.write_text("debug history")
        data = self.root / "data"
        old_profile = data / "fixture"
        old_profile.mkdir(parents=True)
        (old_profile / "termgrid.log").write_text("previous profile log")
        (data / "launcher.log").write_text("launcher history\n")
        profile_logs = logs_dir(self.root, "fixture")
        profile_logs.mkdir(parents=True)
        (profile_logs / "termgrid.log").write_text("current profile log")

        for _ in range(2):
            migrate_logs(self.root)
            migrate_logs(self.root, "fixture")

        self.assertFalse(legacy.exists())
        self.assertEqual("debug history", (logs_dir(self.root) / legacy.name).read_text())
        self.assertEqual("previous profile log", (old_profile / "termgrid.log").read_text())
        self.assertEqual("current profile log", (profile_logs / "termgrid.log").read_text())
        self.assertFalse((logs_dir(self.root) / "setup.log").exists())
        log = (logs_dir(self.root) / "launcher.log").read_text()
        self.assertTrue(log.startswith("launcher history\n"))
        self.assertEqual(2, log.count("Moved "))

    def test_locked_legacy_log_still_allows_launch_and_later_moves(self):
        (self.root / "config").mkdir()
        (self.root / "config" / "default.jsonc").write_text('{"min_port": 8791, "max_port": 8800, "settings": {}}')
        layout = layouts_dir(self.root) / "default.jsonc"
        layout.parent.mkdir()
        layout.write_text('{"workspaces": [{"workspace": "Fixture", "panes": []}]}')
        locked = self.root / "data" / "launcher.log"
        locked.parent.mkdir()
        locked.write_bytes(b"locked history\n")
        other = self.root / "debug.log"
        other.write_bytes(b"debug history\n")
        move = path_migration.move_if_available

        def move_with_lock(old, destination):
            if old == locked:
                raise PermissionError("simulated sharing violation")
            return move(old, destination)

        with (patch.object(launch_entry, "app_root", return_value=self.root),
              patch.object(path_migration, "move_if_available", side_effect=move_with_lock),
              patch("backend.error_report.report"),
              patch("backend.launcher.main", return_value=0) as launch,
              patch.dict(os.environ, {}, clear=True)):
            self.assertEqual(0, launch_entry.main(["--config", str(layout)]))

        self.assertEqual(layout, launch.call_args.args[0].path)
        self.assertEqual(locked, runtime_log_path(self.root, "launcher.log"))
        deferred = locked.read_bytes()
        self.assertTrue(deferred.startswith(b"locked history\n"))
        self.assertIn(b"PermissionError", deferred)
        self.assertNotIn(b"simulated sharing violation", deferred)
        destination = logs_dir(self.root) / locked.name
        self.assertFalse(destination.exists())
        self.assertEqual(b"debug history\n", (logs_dir(self.root) / "debug.log").read_bytes())
        self.assertFalse(other.exists())
        with (patch.object(launch_entry, "app_root", return_value=self.root),
              patch("backend.launcher.main", return_value=0), patch.dict(os.environ, {}, clear=True)):
            self.assertEqual(0, launch_entry.main(["--config", str(layout)]))
        self.assertFalse(locked.exists())
        self.assertEqual(destination, runtime_log_path(self.root, "launcher.log"))
        self.assertTrue(destination.read_bytes().startswith(deferred))

    def test_bare_derek_layout_from_launcher_cli_without_wsh(self):
        app = self.root / "termgrid"
        shutil.copytree(ROOT / "backend", app / "backend", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "config", app / "config")
        integration = self.root / "agentchattr"
        python = integration / ".venv" / "Scripts" / "python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        for name in ("wrapper.py", "wrapper_pty.py", "pty_bridge.py", "pty_activity.py"):
            (integration / name).touch()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "pwsh.exe").touch(mode=0o755)
        env = os.environ | {
            "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            "COMSPEC": sys.executable,
            "TERMGRID_LAUNCH_CONFIG": "derek.jsonc",
            "TERMGRID_CONFIG_CALLER_DIR": str(self.root),
        }
        env.pop("TERMGRID_VALIDATION_FILE", None)
        command = (
            "import os, sys; from backend.launch_entry import main; "
            "status = main(['--validate']); "
            "sys.exit(status) if status else print(os.environ['TERMGRID_INSTANCE_CONFIG'])"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", command], cwd=app, env=env, text=True, capture_output=True,
            timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(str(layouts_dir(app) / "derek.jsonc"), result.stdout.strip())

    def test_locked_rotated_log_leaves_the_pair_available_for_retry(self):
        old_dir = self.root / "data" / "fixture"
        old_dir.mkdir(parents=True)
        old = old_dir / "diagnostics.jsonl"
        rotated = old.with_name(old.name + ".1")
        old.write_bytes(b"current\n")
        rotated.write_bytes(b"previous\n")
        move = path_migration.move_if_available

        def move_with_lock(source, destination):
            if source == rotated:
                raise PermissionError("simulated sharing violation")
            return move(source, destination)

        with patch.object(path_migration, "move_if_available", side_effect=move_with_lock):
            migrate_logs(self.root, "fixture")

        self.assertEqual(old, runtime_log_path(self.root, old.name, "fixture"))
        self.assertTrue(rotated.exists())
        migrate_logs(self.root, "fixture")
        destination = logs_dir(self.root, "fixture")
        self.assertEqual(b"current\n", (destination / old.name).read_bytes())
        self.assertEqual(b"previous\n", (destination / rotated.name).read_bytes())
        self.assertFalse(old.exists())
        self.assertFalse(rotated.exists())

    def test_a_deferred_layout_still_runs_normal_validation(self):
        old = self.root / "default.jsonc"
        old.write_text("invalid layout", encoding="utf-8")
        with (patch.object(launch_entry, "app_root", return_value=self.root),
              patch.object(path_migration, "move_if_available", side_effect=PermissionError),
              patch("backend.error_report.report") as report,
              patch("backend.launcher.main") as launch,
              patch.dict(os.environ, {}, clear=True)):
            self.assertEqual(1, launch_entry.main(["--config", str(old)]))

        launch.assert_not_called()
        self.assertIn(str(old), report.call_args.args[0])
        self.assertIn("Expecting value", report.call_args.args[0])
        self.assertTrue(old.is_file())

    def test_only_missing_root_generic_paths_alias_default(self):
        current = layouts_dir(self.root) / "default.jsonc"
        self.assertEqual(current, select_layout(self.root, self.root / "generic.json"))
        old_generic = self.root / "generic.json"
        old_generic.touch()
        self.assertEqual(old_generic, select_layout(self.root, old_generic))
        external = self.root / "elsewhere" / "generic.json"
        self.assertEqual(external, select_layout(self.root, external))
        external_default = external.with_name("default.jsonc")
        self.assertEqual(external_default, select_layout(self.root, "./default.jsonc", base=external.parent))
        with patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": str(external_default)}):
            self.assertEqual(external_default, select_layout(self.root))

    def test_diagnostics_without_destination_moves_with_its_previous_copy(self):
        old = self.root / "data" / "fixture"
        old.mkdir(parents=True)
        (old / "diagnostics.jsonl").write_bytes(b"latest\n")
        (old / "diagnostics.jsonl.1").write_bytes(b"previous\n")
        (old / "screen-parser.jsonl.1").write_bytes(b"no base\n")
        destination = logs_dir(self.root, "fixture")

        migrate_logs(self.root, "fixture")

        self.assertEqual(b"latest\n", (destination / "diagnostics.jsonl").read_bytes())
        self.assertEqual(b"previous\n", (destination / "diagnostics.jsonl.1").read_bytes())
        self.assertFalse((old / "diagnostics.jsonl").exists())
        self.assertFalse((old / "diagnostics.jsonl.1").exists())
        self.assertTrue((old / "screen-parser.jsonl.1").is_file())
        self.assertFalse((destination / "screen-parser.jsonl.1").exists())
        audit = (logs_dir(self.root) / "launcher.log").read_text()
        self.assertEqual(2, audit.count("Moved "))
        self.assertNotIn("previous\n", audit)

    def test_existing_diagnostics_without_a_previous_copy_moves_by_itself(self):
        old = self.root / "data" / "fixture"
        old.mkdir(parents=True)
        (old / "diagnostics.jsonl").write_bytes(b"live profile history\n")
        destination = logs_dir(self.root, "fixture")

        migrate_logs(self.root, "fixture")

        self.assertFalse((old / "diagnostics.jsonl").exists())
        self.assertEqual(b"live profile history\n", (destination / "diagnostics.jsonl").read_bytes())
        self.assertFalse((destination / "diagnostics.jsonl.1").exists())

    def test_conflicting_diagnostics_bases_leave_both_histories_separate(self):
        old = self.root / "data" / "fixture"
        destination = logs_dir(self.root, "fixture")
        for directory in (old, destination):
            directory.mkdir(parents=True)
        (old / "diagnostics.jsonl").write_bytes(b"old\n")
        (old / "diagnostics.jsonl.1").write_bytes(b"old previous\n")
        (destination / "diagnostics.jsonl").write_bytes(b"new\n")

        migrate_logs(self.root, "fixture")

        self.assertEqual(b"old\n", (old / "diagnostics.jsonl").read_bytes())
        self.assertEqual(b"old previous\n", (old / "diagnostics.jsonl.1").read_bytes())
        self.assertEqual(b"new\n", (destination / "diagnostics.jsonl").read_bytes())
        self.assertFalse((destination / "diagnostics.jsonl.1").exists())
        self.assertFalse((logs_dir(self.root) / "launcher.log").exists())
