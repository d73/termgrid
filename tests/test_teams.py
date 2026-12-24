"""Offline directory, HTTP and managed activation regression tests."""

import json
import os
import shutil
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend import service
from backend.app_factory import create_app
from backend.instruction_sync import sync_instructions
from backend.team_activation import TeamLease, validate_profile
from backend.team_store import TeamConflict, TeamStore, check_availability
from backend.team_titles import known_titles, remember_titles
from tests._test_paths import ROOT, TEMP


def directory():
    return {
        "version": 1,
        "agents": {"Jim": {"ai": "codex"}, "Susan": {"ai": "claude"}, "Pat": {"ai": "agy"}, "Lee": {"ai": "codex"}},
        "teams": {
            "Alpha": {"members": {"Jim": {"jobTitle": "Architect", "reportsTo": None}}},
            "Beta": {"members": {"Lee": {"jobTitle": "Reviewer", "reportsTo": "Susan"},
                                 "Susan": {"jobTitle": "Lead"}}},
        },
    }


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        (self.root / "config").mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", self.root / "config/default.template.jsonc")
        self.store = TeamStore(self.root)
        self.value = directory()

    def test_edit_name_and_meeting_space(self):
        from backend.team_operations import edit_team
        revision = self.store.save(self.value, "new")["revision"]
        self.value["teams"]["Alpha"]["meetingSpace"] = "Commons"
        args = self.store, self.value, "Alpha", revision
        review = edit_team(*args, new_name="One")
        with self.assertRaises(TeamConflict):
            edit_team(*args, new_name="Two", confirm=review)
        edit_team(*args, new_name="One", confirm=review)
        teams = self.store.snapshot()["directory"]["teams"]
        self.assertNotIn("Alpha", teams)
        self.assertEqual("Commons", teams["One"]["meetingSpace"])

    def test_manage_teams(self):
        from backend.team_operations import manage_team
        self.store.save(self.value, "new")
        self.value["projects"] = [{"name": "Example", "path": str(self.root), "teams": ["Alpha", "Beta"]}]
        self.store.path.write_text(json.dumps(self.value))
        revision = self.store.snapshot()["revision"]
        folder = self.store.profile_folder("Alpha")
        identity = json.loads((folder / "start.jsonc").read_text())["profile"]
        (folder / "rules.txt").write_text("Keep")
        self.assertEqual(folder.parent, self.root.parent / "profiles" / f"Alpha [{identity}]")
        (folder / "layout-session.json").write_text("session")
        room = folder.parent / "aiChat/config"
        room.mkdir(parents=True)
        (room / "settings.json").write_text("chat")
        request = dict(team="Alpha", action="rename", newName="One", revision=revision)
        with self.assertRaises(TeamConflict):
            manage_team(self.store, request | {"newName": "beta"})
        with patch.object(self.store, "activation", return_value=dict(activeTeam="Alpha", recoveryRequired=False)):
            with self.assertRaises(TeamConflict):
                manage_team(self.store, request)
        with patch.object(self.store.repository, "replace", side_effect=OSError), self.assertRaises(OSError):
            manage_team(self.store, request)
        self.assertTrue((folder / "start.jsonc").exists())
        self.assertEqual((room / "settings.json").read_text(), "chat")
        result = manage_team(self.store, request)
        renamed = self.store.profile_folder("One")
        self.assertEqual(renamed.parent.name, f"One [{identity}]")
        self.assertEqual((renamed / "layout-session.json").read_text(), "session")
        self.assertEqual((renamed.parent / "aiChat/config/settings.json").read_text(), "chat")
        self.assertFalse(room.exists())
        self.assertFalse(folder.parent.exists())
        self.assertFalse((folder / "start.jsonc").exists())
        self.assertEqual(identity, json.loads((self.store.profile_folder("One") / "start.jsonc").read_text())["profile"])
        self.assertEqual("Keep", (self.store.profile_folder("One") / "rules.txt").read_text())
        self.assertEqual(["One", "Beta"], self.store.snapshot()["directory"]["projects"][0]["teams"])
        with self.assertRaises(TeamConflict):
            manage_team(self.store, dict(team="One", action="delete", revision=revision))
        manage_team(self.store, dict(team="One", action="delete", revision=result["revision"]))
        self.assertFalse(renamed.parent.exists())
        archived, = renamed.parent.parent.glob("One *.deleted_*")
        self.assertEqual("chat", (archived / "aiChat/config/settings.json").read_text())
        self.assertEqual("Keep", (archived / "TermGrid/rules.txt").read_text())
        self.assertTrue((archived / "TermGrid/start.jsonc").exists())
        saved = self.store.snapshot()["directory"]
        self.assertEqual(["Beta"], list(saved["teams"]))
        self.assertEqual(["Beta"], saved["projects"][0]["teams"])
        self.assertEqual(self.value["agents"], saved["agents"])

    def test_deleted_profile_retention(self):
        from backend.deleted_profiles import STAMP, purge_deleted
        from backend.team_operations import manage_team
        revision = self.store.save(self.value, "new")["revision"]
        folder = self.store.profile_folder("Alpha").parent
        manage_team(self.store, dict(team="Alpha", action="delete", revision=revision))
        archived, = folder.parent.glob("Alpha *.deleted_*")
        stamp = archived.name.removeprefix(folder.name + ".deleted_")
        boundary = datetime.strptime(stamp, STAMP).replace(tzinfo=timezone.utc) + timedelta(days=7)
        unrelated = folder.parent / ("Other.deleted_" + stamp)
        unrelated.mkdir()
        folder.mkdir()  # Re-created with the original name.
        purge_deleted(self.root, boundary)
        self.assertTrue(archived.exists())
        purge_deleted(self.root, boundary + timedelta(microseconds=1))
        self.assertFalse(archived.exists())
        self.assertTrue(folder.exists())
        self.assertTrue(unrelated.exists())

    def test_interrupted_profile_delete_restores_folder_before_cleanup(self):
        from backend.team_operations import manage_team
        revision = self.store.save(self.value, "new")["revision"]
        folder = self.store.profile_folder("Alpha")
        with patch.object(self.store.repository, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            manage_team(self.store, dict(team="Alpha", action="delete", revision=revision))
        self.assertFalse(folder.parent.exists())
        self.assertIn("Alpha", self.store.snapshot()["directory"]["teams"])
        self.assertTrue((folder / "start.jsonc").exists())
        self.assertFalse(self.store.journal.exists())

    def test_delete_missing_profile_keeps_legacy_copy(self):
        from backend.team_operations import manage_team
        revision = self.store.save(self.value, "new")["revision"]
        folder = self.store.profile_folder("Alpha")
        backup = self.root / "config" / "legacy" / "Alpha"
        backup.parent.mkdir()
        folder.rename(backup)
        manage_team(self.store, dict(team="Alpha", action="delete", revision=revision))
        self.assertEqual(["Beta"], list(self.store.snapshot()["directory"]["teams"]))
        self.assertTrue((backup / "member-1.md").is_file())
        self.assertFalse(folder.exists())

    def test_delete_partial_profile_checks_existing_files_and_rolls_back(self):
        from backend.team_operations import manage_team
        revision = self.store.save(self.value, "new")["revision"]
        folder = self.store.profile_folder("Alpha")
        missing = folder / "member-1.md"
        missing.unlink()
        layout = folder / "start.jsonc"
        original = layout.read_bytes()
        layout.write_bytes(b"local edit")
        request = dict(team="Alpha", action="delete", revision=revision)
        with self.assertRaises(TeamConflict):
            manage_team(self.store, request)
        self.assertEqual(b"local edit", layout.read_bytes())
        layout.write_bytes(original)
        with self.assertRaises(TeamConflict):
            manage_team(self.store, request | {"action": "rename", "newName": "One"})
        with patch.object(self.store.repository, "replace", side_effect=OSError), self.assertRaises(OSError):
            manage_team(self.store, request)
        self.assertFalse(missing.exists())
        self.assertEqual(original, layout.read_bytes())
        manage_team(self.store, request)
        self.assertFalse(layout.exists())
        self.assertNotIn("Alpha", self.store.snapshot()["directory"]["teams"])

    def test_offline_preview_and_idempotent_save(self):
        self.assertEqual({"revision": "new", "affectedTeams": ["Alpha", "Beta"]}, self.store.preview(self.value))
        self.assertFalse(self.store.path.exists())
        self.assertFalse(self.store.data.exists())
        self.store.save(self.value, "new")
        self.store.path.write_text("// Local roster\n" + json.dumps(self.value), encoding="utf-8")
        snapshot = self.store.snapshot()
        self.assertEqual(self.value, snapshot["directory"])
        with patch("backend.team_store.write_bytes", side_effect=AssertionError("unexpected write")):
            self.assertEqual([], self.store.save(self.value, snapshot["revision"])["affectedTeams"])
        self.value["teams"]["Beta"]["members"]["Lee"]["jobTitle"] = "Lead"
        saved = self.store.save(self.value, snapshot["revision"])
        self.assertEqual(["Beta"], saved["affectedTeams"])
        self.assertTrue(self.store.path.read_text(encoding="utf-8").startswith("// Local roster"))
        self.value["agents"]["Jim"].update(model="fixture", effort="high")
        self.assertEqual(["Alpha"], self.store.save(self.value, saved["revision"])["affectedTeams"])
        self.assertEqual(self.value, self.store.snapshot()["directory"])

    def test_stale_and_concurrent_saves_preserve_external_edits(self):
        first = self.store.save(self.value, "new")
        original = self.store.path.read_bytes() + b"// updated\n"
        self.store.path.write_bytes(original)
        with self.assertRaises(TeamConflict):
            self.store.save(self.value, first["revision"])
        with self.store.transaction(), self.assertRaises(TeamConflict):
            self.store.save(self.value, self.store.snapshot()["revision"])
        self.assertEqual(original, self.store.path.read_bytes())

    def test_directory_rejects_invalid_and_duplicate_names(self):
        names = ["jim", "Ｊｉｍ", "", " Jim", "Jim ", "Jim B", "Jim.deleted.123", "CON", "../Jim", "Scratch", "a:b"]
        for name in names:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.value["agents"][name] = {"ai": "agy"}
                self.store.preview(self.value)
            self.value = directory()

    def test_invalid_settings_and_misplaced_fields(self):
        for field, value in [("ai", "unknown"), ("status", "busy"), ("model", "--bad"), ("effort", 1),
                             ("jobTitle", "Builder"), ("args", ["--flag"])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                candidate = directory()
                candidate["agents"]["Jim"][field] = value
                self.store.preview(candidate)
        self.assertFalse(self.store.path.exists())

    def test_membership_and_reporting_validation(self):
        for members in [{}, {"unknown": {"jobTitle": "Builder"}}, {"Jim": {"jobTitle": ""}},
                        {"Jim": {"jobTitle": "Lead", "reportsTo": "Jim"}},
                        {"Jim": {"jobTitle": "Lead", "reportsTo": "Pat"}},
                        {"Jim": {"jobTitle": "Builder"}, "jim": {"jobTitle": "Reviewer"}},
                        {"Jim": {"jobTitle": "Builder", "model": "abc"}},
                        {"Jim": {"jobTitle": "Lead", "reportsTo": "Susan"},
                         "Susan": {"jobTitle": "Lead", "reportsTo": "Pat"},
                         "Pat": {"jobTitle": "Lead", "reportsTo": "Jim"}}]:
            with self.subTest(members=members), self.assertRaises(ValueError):
                self.value["teams"]["Alpha"]["members"] = members
                self.store.preview(self.value)

    def test_member_order_is_per_team_and_must_be_a_permutation(self):
        saved = self.store.save(self.value, "new")
        beta = self.value["teams"]["Beta"]
        beta["order"] = ["Susan", "Lee"]
        self.assertEqual(["Beta"], self.store.save(self.value, saved["revision"])["affectedTeams"])
        self.assertEqual(self.value, self.store.snapshot()["directory"])
        for invalid in [["Susan"], ["Lee", "Lee"], ["Pat", "Lee"]]:
            beta["order"] = invalid
            with self.assertRaisesRegex(ValueError, "exactly once"):
                self.store.preview(self.value)

    def test_direct_save_cannot_leave_an_empty_or_missing_team(self):
        saved = self.store.save(self.value, "new")
        alpha = self.value["teams"].pop("Alpha")
        with self.assertRaises(TeamConflict):
            self.store.save(self.value, saved["revision"])
        self.value["teams"]["Alpha"] = {"members": {}, "vacant": True}
        with self.assertRaises(ValueError):
            self.store.save(self.value, saved["revision"])
        self.assertEqual(self.store.snapshot()["directory"]["teams"]["Alpha"], alpha)

    def test_regular_save_cannot_bypass_retirement(self):
        saved = self.store.save(self.value, "new")
        self.value["agents"]["Pat"]["status"] = "retired"
        with self.assertRaisesRegex(TeamConflict, "archive"):
            self.store.save(self.value, saved["revision"])
        self.assertEqual(directory(), self.store.snapshot()["directory"])

    def test_leave_removal_and_direct_transfer_do_not_allow_reassignment(self):
        self.value["agents"]["Lee"]["status"] = "on_leave"
        saved = self.store.save(self.value, "new")
        alpha = self.value["teams"]["Alpha"]["members"]
        alpha["Lee"] = {"jobTitle": "Builder"}
        with self.assertRaisesRegex(ValueError, "Lee.*Alpha.*Beta"):
            self.store.save(self.value, saved["revision"])
        self.assertNotIn("Lee", self.store.snapshot()["directory"]["teams"]["Alpha"]["members"])
        del self.value["teams"]["Beta"]["members"]["Lee"]
        with self.assertRaisesRegex(TeamConflict, "Lee.*registered"):
            self.store.save(self.value, saved["revision"])
        del alpha["Lee"]
        self.assertEqual(["Beta"], self.store.save(self.value, saved["revision"])["affectedTeams"])
        self.assertIn("Lee", self.store.snapshot()["directory"]["agents"])
        alpha["Lee"] = {"jobTitle": "Builder"}
        revision = self.store.snapshot()["revision"]
        with self.assertRaisesRegex(TeamConflict, "Lee.*registered"):
            self.store.preview(self.value)
        with self.assertRaisesRegex(TeamConflict, "Lee.*registered"):
            self.store.save(self.value, revision)
        self.value["agents"]["Lee"]["status"] = "retired"
        with self.assertRaisesRegex(ValueError, "retired"):
            self.store.preview(self.value)

    def test_concurrent_builder_titles(self):
        titles = [f"Designer{i}" for i in range(6)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda title: remember_titles(self.store.data, [title]), titles))
        self.assertEqual(titles, known_titles(self.store.data))

    def test_guarded_api_and_conflicts(self):
        app = create_app()
        state = app.state.termgrid
        state.layout = SimpleNamespace(root=self.root, path=self.root / "config/default.jsonc")
        state.port = 8791
        origin = "http://127.0.0.1:8791"
        client = TestClient(app, base_url=origin, client=("127.0.0.1", 12345))
        self.addCleanup(client.close)
        with patch.object(TeamStore, "read", side_effect=AssertionError("status read the directory")):
            self.assertEqual(client.get("/api/teams/status").json(), self.store.activation())
        body = {"directory": self.value, "revision": client.get("/api/teams").json()["revision"]}
        self.assertEqual(403, client.put("/api/teams", json=body).status_code)
        titles = "/api/teams/job-titles"
        self.assertEqual(403, client.post(titles, json={"titles": ["Lead"]}).status_code)
        client.headers.update({"Origin": origin, "X-Termgrid-Token": state.token})
        for invalid in ("../test", "NUL", "Worker1", "worker2", "Rules", "", None):
            self.assertEqual(400, client.post(titles, json={"titles": [invalid]}).status_code)
        self.assertEqual(["Lead"], client.post(titles, json={"titles": ["Lead", "Lead"]}).json())
        self.assertEqual(["Lead", "QA"], client.post(titles, json={"titles": ["QA"]}).json())
        self.assertEqual(["Lead", "QA"], client.get("/api/teams").json()["jobTitles"])
        self.assertEqual(400, client.post("/api/teams/draft-preview", json={}).status_code)
        self.assertEqual(400, client.post("/api/teams/draft", json={}).status_code)
        self.assertEqual(400, client.post("/api/teams/validate", json={}).status_code)
        self.assertEqual(200, client.post("/api/teams/validate", json=body).status_code)
        self.assertFalse(self.store.path.exists())
        self.assertEqual(200, client.put("/api/teams", json=body).status_code)
        for team in self.value["teams"]:
            folder = self.store.profile_folder(team)
            for file in ("start.jsonc", "config.jsonc", "member-1.md"):
                self.assertTrue((folder / file).is_file())
        self.assertEqual(409, client.put("/api/teams", json=body).status_code)
        self.assertEqual(self.value, client.get("/api/teams").json()["directory"])

    def profile(self, name):
        panes = []
        for member, membership in self.value["teams"][name]["members"].items():
            role = membership["jobTitle"]
            ai = self.value["agents"][member]["ai"]
            panes.append({"managedAgent": ai, "title": member, "kind": "pane", "job_title": role,
                          "command": ["python", "wrapper.py", ai, "--name", member,
                                      "--role", role, "--inherit-cwd"]})
        return SimpleNamespace(path=self.store.profile_folder(name) / "start.jsonc", panes=panes)

    def test_deploy_uses_only_selected_teams_saved_meeting_space(self):
        from backend.team_builder import deploy_team

        self.value["teams"]["Alpha"]["meetingSpace"] = "Alpha Hall"
        snapshot = dict(directory=self.value, revision="r", activeTeams=[], recoveryTeams=[])
        with (patch.object(self.store, "snapshot", return_value=snapshot),
              patch("backend.team_operations.preflight_team") as preflight,
              patch("backend.team_builder.start_deployment") as start,
              patch.dict(os.environ, TERMGRID_CHAT_FIRST="1", DTU_CHAT_FIRST="1")):
            preflight.return_value.path = "start.jsonc"
            for team, checked, expected in [("Alpha", True, "1"), ("Alpha", False, "0"), ("Beta", True, "1")]:
                deploy_team(self.store, dict(team=team, revision="r", chatFirst=checked, meetingSpace="Forged"))
                env = start.call_args.args[2]
                self.assertEqual(env["DTU_CHAT_FIRST"], expected)
                self.assertEqual(env["TERMGRID_CHAT_FIRST"], expected)

    def test_concurrent_disjoint_profiles_and_released_after_shutdown(self):
        del self.value["teams"]["Beta"]["members"]["Lee"]
        saved = self.store.save(self.value, "new")
        first, second = TeamLease(self.root), TeamLease(self.root)
        first.acquire(self.profile("Alpha"))
        try:
            self.assertEqual("Alpha", self.store.snapshot()["activeTeam"])
            from backend.team_builder import deploy_team
            with patch("backend.team_operations.preflight_team") as preflight, \
                    patch("backend.team_builder.start_deployment") as start:
                preflight.return_value.path = self.profile("Beta").path
                deploy_team(self.store, {"team": "Beta", "revision": saved["revision"]})
                start.assert_called_once()
                with self.assertRaisesRegex(TeamConflict, "Alpha"):
                    deploy_team(self.store, {"team": "Alpha", "revision": saved["revision"]})
            second.acquire(self.profile("Beta"))
            self.addCleanup(second.release, [])
            self.assertCountEqual(self.store.activation()["activeTeams"], ["Alpha", "Beta"])
            check_availability(self.root, "Jim", team="Alpha")
            check_availability(self.root, "Susan", team="Beta")
            with self.assertRaisesRegex(TeamConflict, "Alpha"):
                TeamLease(self.root).acquire(self.profile("Alpha"))
            changed = deepcopy(self.value)
            changed["agents"]["Jim"]["status"] = "on_leave"
            with self.assertRaises(TeamConflict):
                self.store.save(changed, saved["revision"])
            changed = deepcopy(self.value)
            changed["teams"]["Beta"]["members"]["Susan"]["jobTitle"] = "Artist"
            self.store.save(changed, saved["revision"])
            self.value = changed
        finally:
            first.release([])
        try:
            self.assertEqual("Beta", self.store.snapshot()["activeTeam"])
        finally:
            second.release([])
        self.assertIsNone(self.store.snapshot()["activeTeam"])

    def test_stale_managed_profile_is_rejected_before_activation(self):
        self.store.save(self.value, "new")
        for key, value in [("title", "Pat"), ("job_title", "Reviewer"), ("command", [])]:
            profile = self.profile("Alpha")
            profile.panes[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                TeamLease(self.root).acquire(profile)
            self.assertFalse(self.store.owner.exists())
        profile = self.profile("Alpha")
        profile.panes[0]["command"].extend(["--", "--model", "stale"])
        with self.assertRaisesRegex(ValueError, "model"):
            validate_profile(self.root, profile)

    def test_every_team_agent_requires_the_matching_provider(self):
        self.store.save(self.value, "new")
        for name in ("Alpha", "Beta"):
            profile = self.profile(name)
            self.assertEqual(validate_profile(self.root, profile), name)
            del profile.panes[0]["managedAgent"]
            with self.assertRaisesRegex(ValueError, "Stale runtime"):
                validate_profile(self.root, profile)
            profile.panes[0]["managedAgent"] = "unexpected"
            with self.assertRaisesRegex(ValueError, "Stale runtime"):
                validate_profile(self.root, profile)

    def test_recovery_uses_one_registry_snapshot_and_keeps_live_owners(self):
        self.store.save(self.value, "new")
        markers = []
        for name in ("Alpha", "Beta"):
            marker, lock = self.store.lease_paths(name)
            record = json.dumps({"team": name, "pid": os.getpid()})
            marker.write_text(record)
            lock.write_text("0" + record)
            markers.append(marker)
        with self.store.transaction(), patch.object(self.store, "read", wraps=self.store.read) as read:
            self.store.repair_abandoned(["Alpha", "Beta"])
            read.assert_called_once_with()
        self.assertTrue(all(marker.exists() for marker in markers))

    def test_abandoned_lease_becomes_deployable(self):
        import subprocess
        self.store.save(self.value, "new")
        marker, lock = self.store.lease_paths("Alpha")
        with subprocess.Popen([sys.executable, "-c", "pass"], creationflags=subprocess.CREATE_NO_WINDOW) as child:
            pid = child.pid
        del child
        record = json.dumps({"team": "Alpha", "pid": pid})
        marker.write_text(record)
        lock.write_text("0" + record)
        self.assertFalse(self.store.snapshot()["recoveryRequired"])
        self.assertFalse(marker.exists())

    def test_unverified_shutdown_blocks_only_its_team(self):
        self.store.save(self.value, "new")
        lease = TeamLease(self.root)
        lease.acquire(self.profile("Alpha"))
        pane = Mock()
        pane.process.isalive.return_value = True
        with self.assertRaises(TeamConflict):
            lease.release([pane])
        self.assertTrue(self.store.snapshot()["recoveryRequired"])
        with self.assertRaisesRegex(TeamConflict, "previous team shutdown"):
            check_availability(self.root, "Jim")
        with self.assertRaisesRegex(TeamConflict, "Verify"):
            TeamLease(self.root).acquire(self.profile("Alpha"))
        other = TeamLease(self.root)
        other.acquire(self.profile("Beta"))
        self.addCleanup(other.release, [])
        check_availability(self.root, "Susan", team="Beta")

    def test_ordinary_layout_never_claims_team_lock(self):
        lease = TeamLease(self.root)
        lease.acquire(SimpleNamespace(path=self.root / "config/Trio/start.jsonc"))
        lease.release([])
        self.assertFalse(self.store.data.exists())

    def test_service_claims_before_hooks_and_releases_on_start_failure(self):
        for filename in ("default.template.jsonc", "default.jsonc"):
            shutil.copyfile(ROOT / "config" / filename, self.root / "config" / filename)
        web = self.root / "static"
        web.mkdir()
        (web / "index.html").touch()
        self.store.save(self.value, "new")
        directory_path = self.store.profile_folder("Alpha")
        self.assertTrue(directory_path.is_dir())
        client = self.root / "aichat/wrappers/managed.py"
        client.parent.mkdir(parents=True)
        client.touch()
        catalog = {"pane_templates": {"codex": {
            "executable": sys.executable, "ptyBridge": True,
            "args": [str(self.root / "wrapper.py"), "codex", "--name", "${name}", "--role", "${job_title}",
                     "--inherit-cwd"],
        }}}
        layout = {"profile": "Alpha", "config_file": "config.jsonc", "startup_cmd": ["./fixture-only.exe"],
                  "workspaces": [{"workspace": "AI", "panes": [
                      {"name": "Jim", "job_title": "Architect", "template": "codex"}]}]}
        path = directory_path / "start.jsonc"
        path.write_text(json.dumps(layout), encoding="utf-8")
        (directory_path / "config.jsonc").write_text(json.dumps(catalog), encoding="utf-8")

        def check_hook(*args):
            self.assertEqual("Alpha", self.store.snapshot()["activeTeam"])
            with self.assertRaisesRegex(TeamConflict, "Alpha"):
                TeamLease(self.root).acquire(self.profile("Alpha"))
            raise RuntimeError("fixture failure")

        with (patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": str(path)}),
              patch.dict(os.environ, {"DTU_CHAT_ENDPOINT": "{}"}),
              patch("backend.picker.prepare", return_value=({"AICHAT_PORT": "8338", "DTU_CHAT_TEAM": "Alpha"}, {"pid": 1234})),
              patch.multiple(service, INSTALL_ROOT=self.root, STATIC_ROOT=web),
              patch.object(service, "run_startup_hook", side_effect=check_hook) as hook):
            other = TeamLease(self.root)
            other.acquire(self.profile("Alpha"))
            try:
                with self.assertRaisesRegex(TeamConflict, "Alpha"):
                    service.main()
                hook.assert_not_called()
                with self.assertRaisesRegex(ValueError, "activation"):
                    sync_instructions(path, self.root)
            finally:
                other.release([])
            with self.assertRaisesRegex(RuntimeError, "fixture failure"):
                service.main()
            hook.assert_called_once()
            self.assertFalse(self.store.owner.exists())
