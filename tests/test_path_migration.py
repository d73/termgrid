import os
import stat
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from backend.instance import Profile
from backend.paths import (
    layouts_dir,
    logs_dir,
    personal_default_layout,
    profile_data_dir,
    runtime_log_path,
    select_layout,
    shipped_default_layout,
)
from tests._test_paths import TEMP


class LayoutPathTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))

    def test_explicit_paths_never_redirect_or_move(self):
        current = layouts_dir(self.root) / "work.jsonc"
        current.parent.mkdir(parents=True)
        current.write_text("current")
        selected = self.root / current.name
        for name in ("work.jsonc", "generic.json", "default.jsonc"):
            self.assertEqual(self.root / name, select_layout(self.root, name, base=self.root))
        selected.write_text("other")
        self.assertEqual(selected, select_layout(self.root, selected))
        self.assertEqual(current, select_layout(self.root, current))
        self.assertEqual("other", selected.read_text())
        self.assertEqual("current", current.read_text())

    def test_default_precedence_and_explicit_selection(self):
        shipped = shipped_default_layout(self.root)
        personal = personal_default_layout(self.root)
        self.assertEqual(self.root / "config" / "default.jsonc", shipped)
        self.assertEqual(layouts_dir(self.root) / "default.local.jsonc", personal)
        personal.parent.mkdir(parents=True)
        shipped.touch()
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(shipped, select_layout(self.root))
            personal.touch()
            self.assertEqual(personal, select_layout(self.root))
            self.assertEqual(shipped, select_layout(self.root, shipped))
            self.assertEqual(personal, select_layout(self.root, personal))
            with patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": str(shipped)}):
                self.assertEqual(shipped, select_layout(self.root))
        self.assertFalse((self.root / "data").exists())

    def test_explicit_symlink_is_rejected(self):
        layouts_dir(self.root).mkdir(parents=True)
        for link in (self.root / "dchatroom.jsonc", layouts_dir(self.root) / "dchatroom.jsonc",
                     layouts_dir(self.root) / "default.local.jsonc"):
            with self.subTest(link=link):
                try:
                    link.symlink_to(self.root / "missing target.jsonc")
                except OSError as error:
                    self.skipTest(f"symlinks unavailable: {error}")
                try:
                    with self.assertRaisesRegex(ValueError, "redirected layout path") as error:
                        select_layout(self.root, link)
                    self.assertIn(str(link), str(error.exception))
                finally:
                    link.unlink()

    def test_symbolic_link_metadata_is_rejected_without_resolving_target(self):
        layout = layouts_dir(self.root) / "dchatroom.jsonc"
        layout.parent.mkdir(parents=True)
        lstat = Path.lstat

        def inspect(path):
            if path == layout:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            return lstat(path)

        with patch.object(Path, "lstat", inspect):
            with self.assertRaisesRegex(ValueError, "redirected layout path") as error:
                select_layout(self.root, layout)
        self.assertIn(str(layout), str(error.exception))

    @unittest.skipUnless(os.name == "nt", "Windows directory junction")
    def test_junction_components_are_rejected_even_if_inside_app_root(self):
        outside = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))
        inside = self.root / "inside"
        inside.mkdir()
        (self.root / "config").mkdir()
        for link, target in ((layouts_dir(self.root), inside), (layouts_dir(self.root), outside)):
            with self.subTest(target=target):
                result = subprocess.run(
                    ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                    capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                try:
                    with self.assertRaisesRegex(ValueError, "redirected layout path") as error:
                        select_layout(self.root, layouts_dir(self.root) / "dchatroom.jsonc")
                    self.assertIn(str(link), str(error.exception))
                    with self.assertRaisesRegex(ValueError, "redirected layout path"):
                        personal_default_layout(self.root)
                finally:
                    link.rmdir()

    @unittest.skipUnless(os.name == "nt", "Windows directory junction")
    def test_alternate_app_root_spelling_keeps_component_checks(self):
        parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP)))

        def junction(link, target):
            result = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.addCleanup(link.rmdir)

        alternate_root = parent / "alternate"
        junction(alternate_root, self.root)
        current = layouts_dir(self.root) / "work.jsonc"
        current.parent.mkdir(parents=True)
        current.touch()
        requested = layouts_dir(alternate_root) / current.name
        self.assertEqual(current, select_layout(self.root, requested))
        external = parent / "external"
        external.mkdir()
        current.unlink()
        current.parent.rmdir()
        junction(current.parent, external)
        with self.assertRaisesRegex(ValueError, "redirected layout path"):
            select_layout(self.root, requested)

    @unittest.skipUnless(os.name == "nt", "Windows profile name rules")
    def test_windows_profile_casing_preserves_lock_and_rejects_device_names(self):
        shipped = shipped_default_layout(self.root)
        with patch.dict(os.environ, {"TERMGRID_PROFILE": "DEFAULT"}, clear=True):
            self.assertEqual(shipped, select_layout(self.root))
        self.assertEqual(profile_data_dir(self.root, "default"), profile_data_dir(self.root, "DEFAULT"))
        with patch.dict(os.environ, {"TERMGRID_PROFILE": "CON"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Invalid Windows profile directory name"):
                select_layout(self.root)

    def test_control_requires_exact_layout(self):
        current = layouts_dir(self.root) / "work.jsonc"
        running = SimpleNamespace(layout=self.root / current.name)
        with (patch("backend.instance.locked", return_value=True),
              patch("backend.instance.live_records", return_value=[running])):
            profile = Profile(self.root, current, "fixture")
            with self.assertRaisesRegex(RuntimeError, "is in use by layout"):
                profile.find()
            running.layout = current
            self.assertIs(running, profile.find())

    def test_log_selection_never_moves_old_files(self):
        old = self.root / "data" / "fixture" / "termgrid.log"
        old.parent.mkdir(parents=True)
        old.write_text("history")
        current = runtime_log_path(self.root, old.name, "fixture")
        self.assertEqual(current, logs_dir(self.root, "fixture") / old.name)
        self.assertFalse(current.exists())
        self.assertEqual("history", old.read_text())
