"""Folder links survive team edits but access belongs to one reviewed launch."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.panes import Pane, PaneError
from backend.team_activation import TeamLease
from backend.team_operations import create_team
from backend.team_profiles import offline_layout, profile_files, publish_instructions
from backend.team_projects import change_project, list_projects, project_review, verify_project
from backend.team_retirement import retire_agent
from backend.team_store import TeamConflict, TeamService, TeamStore
from tests._test_paths import ROOT, TEMP


class ProjectTests(unittest.TestCase):
    def setUp(self):
        parent = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve()
        self.root = parent / "TermGrid"
        config = self.root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        self.store = TeamStore(self.root)
        for name in ["Alpha", "Beta"]:
            state = self.store.snapshot()
            directory = state["directory"]
            members = {}
            for provider in ["claude", "codex", "agy"]:
                agent = name + provider
                members[agent] = {"jobTitle": "Reviewer"}
                directory["agents"][agent] = {"ai": provider}
            directory["teams"][name] = {"members": members}
            create_team(self.store, directory, name, state["revision"])
        self.atlas = parent / "Atlas Project"
        self.other = parent / "Other"
        self.other.mkdir()

    def change(self, action="link", path=None, team="Alpha", **kwargs):
        body = {"action": action, "path": str(path or self.atlas), "team": team,
                "revision": self.store.snapshot()["revision"]} | kwargs
        return change_project(self.store, body)

    def test_project_publication_cannot_bypass_team_review(self):
        snapshot = self.store.snapshot()
        snapshot["directory"]["teams"]["Alpha"]["agreement"] = "Unexpected change"
        with self.assertRaisesRegex(TeamConflict, "cannot modify"):
            TeamService(self.store).projects(snapshot["directory"], snapshot["revision"], self.fail)
        self.assertEqual(snapshot["revision"], self.store.read()[1])

    def test_many_to_many_and_missing(self):
        with self.assertRaises(ValueError):
            self.change("create")
        self.assertFalse(self.atlas.exists())
        self.change("create", confirmCreate=str(self.atlas), name="Atlas")
        self.change(team="Beta")
        self.change(path=self.other)
        with self.assertRaises(ValueError):
            self.change(path=str(self.other) + "/.")
        self.assertEqual(len(list_projects(self.store, "Alpha")["items"]), 2)
        (self.atlas / "keep.txt").touch()
        self.change("unlink")
        self.assertTrue((self.atlas / "keep.txt").exists())
        moved = self.atlas.with_name("Moved")
        self.atlas.rename(moved)
        self.assertFalse(list_projects(self.store, "Beta")["items"][1]["available"])
        with self.assertRaises(ValueError):
            project_review(self.store, "Beta", str(self.atlas))
        self.change("locate", team="Beta", replacement=str(moved))
        self.assertEqual(project_review(self.store, "Beta", str(moved))["name"], "Atlas")
        self.change("unlink", path=moved, team="Beta")
        self.assertTrue((moved / "keep.txt").exists())

    def test_project_is_scoped_to_one_launch(self):
        self.change("create", confirmCreate=str(self.atlas))
        review = project_review(self.store, "Alpha", str(self.atlas))
        with self.assertRaises(TeamConflict):
            verify_project(self.store, "Beta", review)
        directory = self.store.snapshot()["directory"]
        files = profile_files(directory, "Alpha")
        layout = offline_layout(self.store, self.store.profile_folder("Alpha"), files)
        lease = TeamLease(self.root)
        lease.acquire(layout, project=review)
        try:
            for definition in layout.panes:
                pane = Pane(definition, None)
                self.assertNotIn("--add-dir", pane.terminal_launch()[0])
                pane.project = review
                command = pane.terminal_launch()[0]
                self.assertEqual(command[-2:], ["--add-dir", str(self.atlas)])
                self.assertEqual(command.count("--"), 1)
                self.assertNotIn("--add-dir", definition["command"])
                self.assertNotEqual(Path(definition["cwd"]), self.atlas)
            self.atlas.rename(self.atlas.with_name("Moved"))
            self.atlas.mkdir()
            with self.assertRaises(PaneError):
                pane.terminal_launch()
        finally:
            lease.release([])
        with self.assertRaises(TeamConflict):
            lease.acquire(layout, project=review)

    def test_retirement_keeps_linked_project(self):
        directory = self.store.snapshot()["directory"]
        files = profile_files(directory, "Alpha")
        layout = offline_layout(self.store, self.store.profile_folder("Alpha"), files)
        publish_instructions(self.store, layout, "Alpha")
        folder = Path(layout.panes[0]["cwd"]) / "Project"
        folder.mkdir()
        self.change(path=folder, team="Beta")
        name = layout.panes[0]["title"]
        args = self.store, name, self.store.snapshot()["revision"]
        review = retire_agent(*args)
        self.assertIn("linked project", review["folders"][0]["keep"])
        retire_agent(*args, typed_name=name, delete_folders=True, confirm=review)
        self.assertTrue(folder.is_dir())

    def test_stale_review_and_protected_paths(self):
        self.change(path=self.other)
        review = project_review(self.store, "Alpha", str(self.other))
        self.change(path=self.other, team="Beta")
        with self.assertRaises(TeamConflict):
            verify_project(self.store, "Alpha", review)
        with self.assertRaises(TeamConflict):
            self.change("unlink", path=self.other, revision=review["revision"])
        for path in ["relative", self.root.anchor, self.root / ".." / "Other"]:
            with self.assertRaises(ValueError):
                self.change(path=path)
        with patch("backend.team_store.write_bytes", side_effect=OSError("full")), self.assertRaises(OSError):
            self.change("unlink", path=self.other)
        self.assertTrue(self.other.is_dir())
        self.assertEqual(len(list_projects(self.store, "Alpha")["items"]), 1)
