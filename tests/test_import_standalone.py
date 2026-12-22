"""Bundled launcher migration with disposable profiles."""

import json
import shutil
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.import_standalone import import_profiles, relocate
from backend.layout_runtime import LayoutRuntime
from backend.team_profiles import CompiledTeamProfile, offline_layout, profile_name
from backend.team_store import TeamConflict, TeamStore
from tests._test_paths import ROOT, TEMP
from tests.test_teams import directory


class ImportStandaloneTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.source = TeamStore(base / "TermGrid")
        self.target = TeamStore(base / "DTU" / "TermGrid")
        self.target.path.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", self.target.path.parent / "default.template.jsonc")
        self.source.profile_folder("Alpha").mkdir(parents=True)
        self.rules = self.source.profile_folder("Alpha") / "rules.txt"
        self.rules.write_bytes(b"Keep my rules")
        self.value = directory()
        self.value["projects"] = [{"name": "External", "path": str(base / "Ideas"), "teams": ["Alpha"]}]
        self.source.path.write_text("// keep this comment\n" + json.dumps(self.value), encoding="utf-8")

    def test_bootstrap_and_no_overwrite(self):
        before = self.source.path.read_bytes()
        self.assertEqual(import_profiles(self.source.root, self.target.root), ["Alpha", "Beta"])
        saved = self.target.read()[0].root.value
        self.assertEqual(saved, self.value)
        self.assertEqual(before, self.source.path.read_bytes())
        self.assertIn("keep this comment", self.target.path.read_text())
        for name in saved["teams"]:
            folder = self.target.profile_folder(name)
            profile = CompiledTeamProfile(saved, name)
            profile.verify(self.target, folder)
            layout = offline_layout(self.target, folder, profile.files)
            for pane in layout.panes:
                self.assertTrue(Path(pane["cwd"]).is_relative_to(self.target.root.parent / "Temp"))
                self.assertTrue(Path(pane["command"][0]).is_relative_to(self.target.root.parent / "aiChat"))
        rules = self.target.profile_folder("Alpha") / "rules.txt"
        self.assertEqual(rules.read_bytes(), self.rules.read_bytes())
        rules.write_bytes(b"local")
        self.assertEqual(import_profiles(self.source.root, self.target.root), [])
        self.assertEqual(rules.read_bytes(), b"local")

    def session(self, name, *, legacy=False, stale=False):
        start = self.source.profile_folder(name) / "start.jsonc"
        start.parent.mkdir(exist_ok=True)
        content = CompiledTeamProfile(self.value, name).files["start.jsonc"]
        start.write_bytes(content)
        state = Path(profile_name(name)) / "layout-session.json"
        path = self.source.root / ("data" if legacy else "config/state") / state
        path.parent.mkdir(parents=True)
        record = {"version": 1, "layout": str(start), "activeWorkspaceId": "AI",
                  "layoutHash": "old" if stale else sha256(content).hexdigest(),
                  "maximized": {"AI": None}, "token": "private",
                  "preferences": {"fontSize": 19, "cursorBlink": False,
                                  "suitePreferences": {"volume": "42"}, "unknown": True}}
        path.write_text(json.dumps(record))
        return self.target.root / "config/state" / state

    def test_restores_preferences_and_only_current_view(self):
        for file in ("scripts/wrapper.py", "aichat/wrappers/managed.py",
                     "aichat/common/pty_bridge.py", ".venv/Scripts/python.exe"):
            required = self.target.root.parent / "aiChat" / file
            required.parent.mkdir(parents=True, exist_ok=True)
            required.touch()
        alpha = self.session("Alpha")
        beta = self.session("Beta", legacy=True, stale=True)
        import_profiles(self.source.root, self.target.root)
        for path in (alpha, beta):
            saved = json.loads(path.read_bytes())
            self.assertNotIn("token", saved)
            self.assertNotIn("unknown", saved["preferences"])
            self.assertEqual("maximized" in saved, path == alpha)
            self.assertEqual("activeWorkspaceId" in saved, path == alpha)
            layout = Path(saved["layout"])
            self.assertTrue(layout.is_relative_to(self.target.root))
            runtime = LayoutRuntime(layout, self.target.root, allow_missing_workspaces=True)
            self.assertEqual(runtime.settings()["fontSize"], 19)
            self.assertFalse(runtime.settings()["cursorBlink"])
            self.assertEqual(runtime.settings()["suitePreferences"], {"volume": "42"})

    def test_upgrade_shared_preferences_once(self):
        alpha = self.session("Alpha")
        with patch("backend.import_standalone.import_settings"):
            import_profiles(self.source.root, self.target.root)
        old, new = [store.root.parent / "aiChat" for store in (self.source, self.target)]
        for root in (old, new):
            (root / "config").mkdir(parents=True)
        settings = new / "config/settings.json"
        original = b'{"font_size":12,"ui_prefs":{"sidebar_mode":"wide"},"channels":["local"]}'
        settings.write_bytes(original)
        (old / "config/settings.json").write_text(json.dumps({
            "font_size": 16, "ui_prefs": {"sounds": False}, "channels": ["old"],
            "away": True, "token": "secret", "work_folder": "private"}))
        for root in (old, self.source.root):
            (root / "data/theme-packs").mkdir(parents=True)
            (root / "data/theme-packs/test.css").write_bytes(b"theme")
        self.assertEqual(import_profiles(self.source.root, self.target.root), [])
        self.assertTrue(alpha.exists())
        self.assertEqual(settings.with_name("settings.json.pre-dtu-import").read_bytes(), original)
        self.assertEqual(json.loads(settings.read_bytes()), {
            "font_size": 16, "channels": ["local"], "ui_prefs": {"sidebar_mode": "wide", "sounds": False}})
        for root in (new, self.target.root):
            self.assertEqual((root / "data/theme-packs/test.css").read_bytes(), b"theme")
        settings.write_bytes(original)
        alpha.write_bytes(b"local")
        import_profiles(self.source.root, self.target.root)
        self.assertEqual(settings.read_bytes(), original)
        self.assertEqual(alpha.read_bytes(), b"local")

    def test_rollback_on_conflict(self):
        folder = self.target.profile_folder("Beta")
        folder.mkdir(parents=True)
        (folder / "start.jsonc").write_text("local")
        with self.assertRaises(TeamConflict):
            import_profiles(self.source.root, self.target.root)
        self.assertFalse(self.target.path.exists())
        self.assertFalse(self.target.profile_folder("Alpha").exists())
        self.assertEqual((folder / "start.jsonc").read_text(), "local")

    def test_failed_registry_write(self):
        with patch("backend.team_store.write_bytes", side_effect=OSError("disk full")), self.assertRaises(OSError):
            import_profiles(self.source.root, self.target.root)
        self.assertFalse(self.target.path.exists())
        self.assertFalse(self.target.profile_folder("Alpha").exists())

    def test_rebase_only_owned_directories(self):
        for component in ("TermGrid", "aiChat", "Temp", "TempOther", "Ideas"):
            old = self.source.root.parent / component / "A B"
            expected = old if component in ("TempOther", "Ideas") else self.target.root.parent / component / "A B"
            self.assertEqual(relocate([str(old)], self.source.root, self.target.root), [str(expected)])
