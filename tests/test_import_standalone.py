"""Bundled launcher migration with disposable profiles."""

import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.import_standalone import import_profiles, relocate
from backend.team_profiles import CompiledTeamProfile, offline_layout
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
