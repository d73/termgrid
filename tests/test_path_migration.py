import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry
from backend.path_migration import migrate_logs
from backend.paths import layouts_dir, logs_dir, select_layout
from tests._test_paths import TEMP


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
        self.assertFalse(logs_dir(self.root).exists())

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
