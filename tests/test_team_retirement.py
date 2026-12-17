"""Retirement only touches disposable, locally created team data."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.team_profiles import create_team, offline_layout, profile_files, publish_instructions
from backend.team_retirement import retire_agent
from backend.team_store import TeamConflict, TeamStore, check_availability
from tests._test_paths import ROOT, TEMP


class RetirementTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        self.store = TeamStore(root)
        self.temp = root.parent / "Temp"
        self.add_team("Alpha")

    def add_team(self, team):
        snapshot = self.store.snapshot()
        directory = snapshot["directory"]
        directory["agents"]["Ada"] = {"ai": "codex"}
        members = {"Ada": {"jobTitle": "Lead"}}
        if team == "Alpha":
            members["Lee"] = {"jobTitle": "Reviewer", "reportsTo": "Ada", "instructions": "Ask Ada."}
            directory["agents"]["Lee"] = {"ai": "claude"}
        directory["teams"][team] = {"members": members}
        result = create_team(self.store, directory, team, snapshot["revision"])
        self.folder = Path(result["path"]).parent
        self.revision = result["revision"]
        self.layout = offline_layout(self.store, self.folder, profile_files(directory, team))

    def review(self):
        return retire_agent(self.store, "Ada", self.revision)

    def retire(self, **kwargs):
        return retire_agent(self.store, "Ada", self.revision, confirm=self.review(), typed_name="Ada", **kwargs)

    def test_confirm_and_reuse(self):
        review = self.review()
        self.assertEqual(review["reports"], ["Lee"])
        self.assertEqual(review["reviewSections"], ["Lee"])
        with self.assertRaises(ValueError):
            retire_agent(self.store, "Ada", self.revision, confirm=review, typed_name="ada")
        self.assertFalse(self.temp.exists())
        archive = self.retire()["archive"]
        self.assertTrue(archive.startswith("Ada.deleted."))
        snapshot = self.store.snapshot()
        directory = snapshot["directory"]
        team = directory["teams"]["Alpha"]
        self.assertEqual(team["paneIds"], {"Lee": "member-2"})
        self.assertIsNone(team["members"]["Lee"]["reportsTo"])
        self.assertIn("Ask Ada.", (self.folder / "member-2.md").read_text(encoding="utf8"))
        self.assertIn("Lead", directory["agents"][archive]["approvedText"])
        directory["agents"][archive]["model"] = "modified"
        with self.assertRaises(TeamConflict):
            self.store.save(directory, snapshot["revision"])
        paths = set()
        for name in ["Beta", "Gamma"]:
            self.add_team(name)
            pane = self.layout.panes[0]
            with self.assertRaises(TeamConflict):
                check_availability(self.store.root, "Ada")
            check_availability(self.store.root, "Ada", pane["workspaceGeneration"])
            publish_instructions(self.store, self.layout, name)
            path = Path(pane["cwd"])
            self.assertTrue(path.name.startswith("Ada.generation-"))
            self.assertTrue((self.temp / "Scratch" / path.name).is_dir())
            paths.add(path)
            self.assertTrue(self.review()["archiveTeam"])
            archive = self.retire()["archive"]
            saved = self.store.snapshot()["directory"]
            self.assertNotIn(name, saved["teams"])
            self.assertIn("Ada", saved["agents"][archive]["archivedTeam"]["members"])
            self.assertFalse(self.folder.exists())
        self.assertEqual(len(paths), 2)
        self.assertEqual(len(self.store.snapshot()["directory"]["agents"]), 4)

    def test_last_member_archive_preserves_project_history_and_allows_name_reuse(self):
        self.retire()
        self.add_team("Beta")
        project = self.store.root.parent / "Project"
        project.mkdir()
        from backend.team_projects import change_project
        for team in ("Alpha", "Beta"):
            result = change_project(self.store, {"team": team, "action": "link", "path": str(project),
                                                 "revision": self.revision})
            self.revision = result["revision"]
        with patch("backend.team_store.write_bytes", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.retire()
        self.assertIn("Beta", self.store.snapshot()["directory"]["teams"])
        self.assertTrue((self.folder / "start.jsonc").exists())
        key = self.retire()["archive"]
        saved = self.store.snapshot()["directory"]
        self.assertEqual(saved["projects"][0]["teams"], ["Alpha"])
        self.assertEqual(saved["agents"][key]["archivedProjects"][0]["path"], str(project))
        self.assertTrue(project.is_dir())
        self.add_team("Beta")
        self.assertTrue((self.folder / "start.jsonc").is_file())

    def test_explicit_custom_text_is_preserved_even_if_it_matches_a_default(self):
        from backend.team_instructions import worker_text
        value = self.store.snapshot()["directory"]
        lee = value["teams"]["Alpha"]["members"]["Lee"]
        text = worker_text("Reviewer", "Alpha", "Ada")
        lee.update(instructionSource="custom", instructions=text)
        self.revision = self.store.save(value, self.revision)["revision"]
        self.assertEqual(self.review()["reviewSections"], ["Lee"])
        self.retire()
        self.assertIn(text, (self.folder / "member-2.md").read_text(encoding="utf-8"))

    def test_last_report_retiring_refreshes_generated_lead(self):
        from backend.team_instructions import LEAD_TEXT
        value = self.store.snapshot()["directory"]
        value["teams"]["Alpha"]["members"]["Ada"]["instructions"] = LEAD_TEXT
        rev = self.store.save(value, self.revision)["revision"]
        review = retire_agent(self.store, "Lee", rev)
        retire_agent(self.store, "Lee", rev, confirm=review, typed_name="Lee")
        text = (self.folder / "member-1.md").read_text(encoding="utf-8")
        self.assertNotIn("assign work", text)
        self.assertIn("work of the Lead", text)

    def test_retirement_refreshes_generated_handoff_and_preserves_agreement(self):
        value = self.store.snapshot()["directory"]
        team = value["teams"]["Alpha"]
        team["agreement"] = "Keep reviews short."
        team["members"]["Lee"]["instructions"] = (
            "Carry out the work of the Reviewer on Alpha. Confirm scope, report blockers and hand off results to Ada."
        )
        self.revision = self.store.save(value, self.revision)["revision"]
        self.retire()
        text = (self.folder / "member-2.md").read_text(encoding="utf-8")
        self.assertIn("Keep reviews short.", text)
        self.assertIn("hand off results to the human manager.", text)
        self.assertIn("## Current team", text)
        self.assertNotIn("Ada", text)

    def test_opt_in_cleanup_and_stale_review(self):
        publish_instructions(self.store, self.layout, "Alpha")
        review = self.review()
        (self.temp / "Ada" / "notes").write_text("new")
        with self.assertRaises(TeamConflict):
            retire_agent(self.store, "Ada", self.revision, confirm=review, typed_name="Ada", delete_folders=True)
        cleanup = self.retire(delete_folders=True)["cleanup"]
        self.assertEqual([item.get("deleted") for item in cleanup], [True, True], cleanup)
        self.assertFalse((self.temp / "Ada").exists())
        self.assertTrue((self.temp / "Lee").exists())

    def test_locked_file_preserves_entire_folder(self):
        publish_instructions(self.store, self.layout, "Alpha")
        folder = self.temp / "Ada"
        (folder / "notes").touch()
        with (folder / "zlocked").open("wb"):
            before = set(folder.iterdir())
            result = self.retire(delete_folders=True)
            self.assertIn("locked", result["cleanup"][0]["keep"])
            self.assertEqual(before, set(folder.iterdir()))

    def test_late_failure_reports_partial_cleanup(self):
        publish_instructions(self.store, self.layout, "Alpha")
        folder = self.temp / "Ada"
        locked = folder / "zlocked"
        locked.touch()
        unlink = Path.unlink

        def fail_late(path, *args, **kwargs):
            if path == locked:
                raise PermissionError(path)
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail_late):
            result = self.retire(delete_folders=True)
        self.assertIn("Partial cleanup", result["cleanup"][0]["keep"])
        self.assertTrue((folder / ".termgrid-agent.json").is_file())

    def test_preserve_unverified_and_git_folders(self):
        (self.temp / "Ada").mkdir(parents=True)
        publish_instructions(self.store, self.layout, "Alpha")
        (self.temp / "Scratch" / "Ada" / ".git").write_text("worktree")
        cleanup = self.retire(delete_folders=True)["cleanup"]
        self.assertTrue(all("keep" in item and Path(item["path"]).is_dir() for item in cleanup))

    def test_running_team_and_interrupted_save(self):
        active = {"activeTeam": "Alpha", "recoveryRequired": False}
        with patch.object(self.store, "activation", return_value=active), self.assertRaises(TeamConflict):
            self.review()
        publish_instructions(self.store, self.layout, "Alpha")
        with (patch("backend.team_store.write_bytes", side_effect=KeyboardInterrupt),
              self.assertRaises(KeyboardInterrupt)):
            self.retire(delete_folders=True)
        self.assertEqual(self.store.snapshot()["revision"], self.revision)
        self.assertTrue((self.folder / "member-1.md").exists())
        self.assertTrue((self.temp / "Ada").exists())

    def test_no_manual_rename(self):
        directory = self.store.snapshot()["directory"]
        directory["agents"]["Eve"] = directory["agents"].pop("Ada")
        members = directory["teams"]["Alpha"]["members"]
        members["Eve"] = members.pop("Ada")
        members["Lee"]["reportsTo"] = "Eve"
        with self.assertRaises(TeamConflict):
            self.store.save(directory, self.revision)
