"""Exercise editing and drafting without real profiles or provider requests."""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from backend.team_drafts import draft, review
from backend.team_operations import create_team, edit_team
from backend.team_profiles import preview, verify_files
from backend.team_store import TeamConflict, TeamStore
from tests._test_paths import ROOT, TEMP


class EditTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        config = self.root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        self.store = TeamStore(self.root)
        self.team = {"members": {"Ada": {"jobTitle": "Lead"}, "Lee": {"jobTitle": "Reviewer"}}}
        self.value = {"version": 1, "agents": {"Ada": {"ai": "claude"}, "Lee": {"ai": "codex"}},
                      "teams": {"Alpha": self.team}}
        result = create_team(self.store, self.value, "Alpha", "new")
        self.revision = result["revision"]
        self.folder = Path(result["path"]).parent

    def edit(self, confirm=None):
        return edit_team(self.store, self.value, "Alpha", self.revision, confirm=confirm)

    def test_rename_requires_matching_review_and_stopped_team(self):
        self.team["members"]["Alex"] = self.team["members"].pop("Ada")
        self.value["agents"]["Alex"] = self.value["agents"].pop("Ada")
        with self.assertRaisesRegex(TeamConflict, "retain"):
            self.edit()

        def rename(confirm=None):
            return edit_team(self.store, self.value, "Alpha", self.revision,
                             renames={"Ada": "Alex"}, confirm=confirm)

        review = rename()
        self.assertEqual(review["renames"], {"Ada": "Alex"})
        with self.assertRaisesRegex(TeamConflict, "Review"):
            rename(review | {"renames": {"Lee": "Alex"}})
        active = self.store.activation() | {"activeTeams": ["Alpha"]}
        with patch.object(self.store, "activation", return_value=active), self.assertRaisesRegex(TeamConflict, "Stop"):
            rename(review)
        self.assertEqual(self.revision, self.store.snapshot()["revision"])
        rename(review)
        verify_files(self.root, self.folder, preview(self.store, self.value, "Alpha")[1])

    def test_noop_and_selective_edit(self):
        with patch("backend.team_edits.write_bytes", side_effect=AssertionError("unexpected write")):
            self.assertEqual(self.revision, self.edit(self.edit())["revision"])
        self.team["members"]["Lee"]["instructions"] = "Run tests."
        summary = self.edit()
        self.assertEqual([str(self.folder / "member-2.md")], summary["files"])
        self.edit(summary)
        with self.assertRaises(TeamConflict):
            self.edit(summary)
        self.assertIn("Run tests.", (self.folder / "member-2.md").read_text(encoding="utf-8"))

    def test_direct_save_updates_managed_files(self):
        self.value["agents"]["Ada"]["status"] = "on_leave"
        result = self.store.save(self.value, self.revision)
        verify_files(self.root, self.folder, preview(self.store, self.value, "Alpha")[1])
        self.revision = result["revision"]
        self.assertEqual(self.edit()["files"], [])

    def test_review_cannot_approve_different_content_for_same_files(self):
        member = self.team["members"]["Lee"]
        member["instructions"] = "First draft"
        summary = self.edit()
        member["instructions"] = "Second draft"
        with self.assertRaisesRegex(TeamConflict, "effects"):
            self.edit(summary)
        self.assertEqual(self.revision, self.store.snapshot()["revision"])

    def test_multi_profile_save_recovers_together(self):
        self.value["teams"]["Beta"] = {"members": {"Sol": {"jobTitle": "Designer"}}}
        self.value["agents"]["Sol"] = {"ai": "agy"}
        revision = create_team(self.store, self.value, "Beta", self.revision)["revision"]
        saved = self.store.snapshot()["directory"]
        for name, team in self.value["teams"].items():
            team["agreement"] = "New agreement for " + name
        with (patch("backend.team_store.write_bytes", side_effect=KeyboardInterrupt),
              self.assertRaises(KeyboardInterrupt)):
            self.store.save(self.value, revision)
        self.assertEqual(saved, self.store.snapshot()["directory"])
        for name in saved["teams"]:
            verify_files(self.root, self.store.profile_folder(name), preview(self.store, saved, name)[1])
        self.store.save(self.value, revision)
        for name in saved["teams"]:
            verify_files(self.root, self.store.profile_folder(name), preview(self.store, self.value, name)[1])

    def test_interrupted_commit_recovers_original(self):
        self.team.update(agreement="Changed agreement")
        summary = self.edit()
        with (patch("backend.team_store.write_bytes", side_effect=KeyboardInterrupt),
              self.assertRaises(KeyboardInterrupt)):
            self.edit(summary)
        self.assertTrue(self.store.journal.exists())
        old = self.store.snapshot()
        self.assertEqual(self.revision, old["revision"])
        verify_files(self.root, self.folder, preview(self.store, old["directory"], "Alpha")[1])
        self.assertFalse(self.store.journal.exists())

    def test_conflict_preserves_edits(self):
        self.team.update(agreement="Changed agreement")
        summary = self.edit()
        path = self.folder / "member-1.md"
        path.write_bytes(b"hand edited")
        with self.assertRaisesRegex(TeamConflict, "member-1.md"):
            self.edit(summary)
        self.assertEqual(b"hand edited", path.read_bytes())

    def test_adding_peer_refreshes_every_document_and_keeps_approved_prose(self):
        self.team["agreement"] = "Pair before merging."
        self.team["members"]["Lee"]["instructions"] = "Check the release notes."
        self.revision = self.edit(self.edit())["revision"]
        self.team["members"]["Sam"] = {"jobTitle": "Writer", "reportsTo": "Ada"}
        self.value["agents"]["Sam"] = {"ai": "codex"}
        review = self.edit()
        for i in range(1, 4):
            self.assertIn(str(self.folder / f"member-{i}.md"), review["files"])
        self.edit(review)
        for i in range(1, 4):
            text = (self.folder / f"member-{i}.md").read_text(encoding="utf-8")
            self.assertIn("Pair before merging.", text)
            self.assertIn("Sam · Writer · reports to Ada", text)
            self.assertEqual(i == 2, "Check the release notes." in text)

    def test_removal_keeps_identity_and_pane_number(self):
        del self.team["members"]["Ada"]
        self.team["paneIds"] = {"Lee": "member-2"}
        self.edit(self.edit())
        self.assertFalse((self.folder / "member-1.md").exists())
        self.assertTrue((self.folder / "member-2.md").exists())
        self.assertIn("Ada", self.store.snapshot()["directory"]["agents"])
        self.value["teams"]["Beta"] = {"members": {"Ada": {"jobTitle": "Reviewer"}}}
        with self.assertRaisesRegex(TeamConflict, "registered"):
            create_team(self.store, self.value, "Beta", self.store.snapshot()["revision"])
        self.assertFalse((self.folder.parent / "Beta").exists())

    def test_geometry(self):
        rect = dict(x=0, y=0, w=12, h=6, workspace="AI")
        self.team["positions"] = {"Ada": rect, "Lee": rect.copy()}
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.edit()
        rect.update(x=1)
        with self.assertRaisesRegex(ValueError, "outside"):
            self.edit()
        rect.update(x=0, workspace="Planning")
        self.edit(self.edit())
        self.assertEqual(["Planning", "AI"], [p["workspace"] for p in preview(self.store, self.value, "Alpha")[2]])


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))) / "TermGrid"
        self.body = {"provider": "codex", "section": "Lee", "template": "General", "guidance": "Review",
                     "roster": [{"name": "Lee", "jobTitle": "Reviewer", "reportsTo": "You"}]}
        self.body["approved"] = review(self.body)
        self.cancel = Event()
        self.enterContext(patch("backend.team_providers.shutil.which", return_value="stub.exe"))

    def test_prompt_is_bound_to_provider_and_input(self):
        for change in ({"provider": "claude"}, {"guidance": "New"}, {"approved": None},
                       {"model": "different"}, {"effort": "high"}):
            with self.assertRaises(ValueError):
                draft(self.root, self.body | change, self.cancel)
        with self.assertRaises(ValueError):
            review(self.body | {"roster": [self.body["roster"][0] | {"path": "private"}]})

    def test_reviewed_settings_reach_the_selected_cli(self):
        def fake(argv, root, env, output, **kwargs):
            output.write(b"Draft")
            return 0

        for ai, model, effort, expected in (
            ("codex", "test-model", "high", ["--config", 'model_reasoning_effort="high"', "-"]),
            ("claude", "test-model", "max", ["--effort", "max"]),
            ("agy", "gemini-test", "", []),
        ):
            body = self.body | {"provider": ai, "model": model, "effort": effort}
            with self.subTest(ai=ai), patch("backend.team_drafts.run_command", side_effect=fake) as run:
                draft(self.root, body | {"approved": review(body)}, self.cancel)
                argv = run.call_args.args[0]
                self.assertEqual(argv[argv.index("--model"):], ["--model", model, *expected])
        for change in ({"provider": "agy", "model": "claude-test"}, {"model": "--bad"}, {"effort": "bad"}):
            with self.assertRaises(ValueError):
                review(self.body | change)

    def test_saved_prose_is_reviewed_and_bound_to_approval(self):
        body = self.body | {"savedAgreement": "Pair up.", "savedInstructions": "Check releases."}
        approved = review(body)
        self.assertIn("Pair up.", approved["prompt"])
        self.assertIn("Check releases.", approved["prompt"])
        with self.assertRaisesRegex(ValueError, "Review the prompt"):
            draft(self.root, body | {"approved": approved, "savedAgreement": "Changed"}, self.cancel)

    def test_single_call_and_cancellation(self):
        def fake(argv, root, env, output, **options):
            self.assertEqual(options["stdin"].read().decode(), self.body["approved"]["prompt"])
            self.assertFalse(any(k.startswith("TERMGRID_") for k in env))
            output.write(b"Draft text")
            return 0

        with patch("backend.team_drafts.run_command", side_effect=fake) as run:
            self.assertEqual({"text": "Draft text"}, draft(self.root, self.body, self.cancel))
            self.cancel.set()
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                draft(self.root, self.body, self.cancel)
            run.assert_called_once()
        self.assertFalse(list((self.root / "logs" / "drafts").iterdir()))
        self.assertFalse((self.root.parent / "Temp").exists())

    def test_timeout(self):
        with (patch("backend.team_drafts.run_command", side_effect=subprocess.TimeoutExpired("stub", 90)),
              self.assertRaisesRegex(RuntimeError, "timed out")):
            draft(self.root, self.body, self.cancel)

    def test_local_process_receives_only_prompt_on_stdin(self):
        command = ["-I", "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"]
        with (patch("backend.team_providers.shutil.which", return_value=sys.executable),
              patch.dict("backend.team_drafts.COMMANDS", codex=command)):
            self.assertEqual(self.body["approved"]["prompt"], draft(self.root, self.body, self.cancel)["text"])
