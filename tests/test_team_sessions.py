"""Verify managed handoff ordering with disposable owners and no provider calls."""

import asyncio
import json
import shutil
import socket
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

from fastapi import HTTPException

from backend import service
from backend.api.control_routes import control_stop, session_review
from backend.app_state import AppState
from backend.instance_lock import InstanceLock, locked, service_lock_path, workspace_lock_path
from backend.panes import Pane, PaneError
from backend.team_operations import create_team, edit_team, preflight_team
from backend.team_profiles import preview
from backend.team_sessions import transition
from backend.team_store import TeamConflict, TeamStore, check_availability
from tests._test_paths import ROOT, TEMP


class SessionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        shutil.copyfile(ROOT / "config/default.jsonc", config / "default.jsonc")
        self.store = TeamStore(root)
        self.team = {"members": {"Ada": {"jobTitle": "Lead"}, "Lee": {"jobTitle": "Reviewer"}}}
        self.value = {"version": 1, "agents": {"Ada": {"ai": "claude"}, "Lee": {"ai": "codex"}},
                      "teams": {"Alpha": self.team}}
        result = create_team(self.store, self.value, "Alpha", "new")
        self.revision = result["revision"]
        self.folder = Path(result["path"]).parent

    def test_workspace_labels_reopen_in_builder(self):
        from backend.layout_runtime import LayoutRuntime
        for path in (".venv/Scripts/python.exe", "scripts/wrapper.py", "aichat/wrappers/managed.py", "aichat/common/pty_bridge.py"):
            file = self.store.root.parent / "aiChat" / path
            file.parent.mkdir(parents=True)
            file.touch()
        for member in self.team["members"]:
            (self.store.root.parent / "Temp" / member).mkdir(parents=True, exist_ok=True)
        runtime = LayoutRuntime(self.folder / "start.jsonc", self.store.root, allow_missing_workspaces=True)
        for label in ("Leaders", "Leadership"):
            settings = runtime.settings()
            settings["workspaces"][0]["name"] = label
            with patch.object(runtime, "prepare_workspaces"):
                runtime.commit(runtime.settings_update(settings))
            directory = self.store.snapshot()["directory"]
            _, _, members = preview(self.store, directory, "Alpha")
            self.assertEqual({m["workspace"] for m in members}, {label})
            reopened = LayoutRuntime(runtime.path, self.store.root, allow_missing_workspaces=True)
            self.assertEqual(reopened.config.workspaces[0]["name"], label)

        before = runtime.path.read_bytes()
        revision = self.store.read()[1]
        settings["workspaces"][0]["name"] = "Rollback"
        with patch.object(runtime, "prepare_workspaces"), patch.object(runtime, "save_session", side_effect=OSError):
            with self.assertRaises(OSError):
                runtime.commit(runtime.settings_update(settings))
        self.assertEqual(runtime.path.read_bytes(), before)
        self.assertEqual(self.store.read()[1], revision)

    def test_imported_workspace_names_follow_ids(self):
        from backend.team_workspace_names import rename_spaces
        team = {"imported": {"workspaces": [{"id": "a", "workspace": "Leaders"},
                                            {"id": "b", "workspace": "Workers"}],
                             "shells": [{"position": {"workspace": "Workers"}}]},
                "positions": {"Ada": {"workspace": "Leaders"}}}
        rename_spaces(team, {"a": ("Old", "Leadership"), "b": ("Workers", "Peons")})
        self.assertEqual(team["positions"]["Ada"]["workspace"], "Leadership")
        self.assertEqual(team["imported"]["shells"][0]["position"]["workspace"], "Peons")

    def active(self):
        self.lock = InstanceLock(self.store.activation_lock)
        self.addCleanup(lambda: self.lock.close() if self.lock else None)
        self.store.owner.write_text('{"team":"Alpha"}', encoding="utf-8")
        self.state = AppState()
        self.state.layout = SimpleNamespace(path=self.folder / "start.jsonc")
        self.state.shutdown = Mock()
        self.state.lifecycle.started()
        self.state.panes["first"] = Pane({"id": "first", "title": "Ada"}, None)

    def switch(self, incoming=None, confirm=None):
        return asyncio.run(transition(self.state, self.store, "Alpha", incoming, confirm=confirm))

    def test_two_windows_confirming_one_review_only_disconnect_once(self):
        self.active()
        review = self.switch()

        async def race():
            return await asyncio.gather(
                *(transition(self.state, self.store, "Alpha", None, confirm=review) for _ in range(2)),
                return_exceptions=True,
            )

        results = asyncio.run(race())
        self.assertEqual(results.count({"disconnecting": True}), 1, results)
        self.assertEqual(sum(isinstance(result, TeamConflict) for result in results), 1, results)
        self.state.shutdown.assert_called_once()

    def test_preflight_and_review_before_shutdown(self):
        self.active()
        review = self.switch()
        self.state.shutdown.assert_not_called()
        self.state.panes["first"].session_generation = "changed"
        with self.assertRaisesRegex(TeamConflict, "changed"):
            self.switch(confirm=review)
        with (patch("backend.team_sessions.preflight_team", side_effect=ValueError("missing CLI")),
              self.assertRaisesRegex(ValueError, "missing CLI")):
            self.switch("Beta")
        self.state.shutdown.assert_not_called()
        self.assertEqual("Alpha", self.store.activation()["activeTeam"])

    def test_stop_only_queues_empty_layout_and_freezes_starts(self):
        self.active()
        review = self.switch()
        self.assertEqual({"disconnecting": True}, self.switch(confirm=review))
        self.state.shutdown.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            self.state.lifecycle.next_layout()
        self.state.lifecycle.verify_exit(self.state.panes.values())
        self.assertFalse(self.state.lifecycle.next_layout().config.panes)
        with self.assertRaisesRegex(PaneError, "stopping"):
            self.state.panes["first"].start()
        with self.assertRaises(TeamConflict):
            self.switch(confirm=review)
        self.assertEqual(self.value, self.store.snapshot()["directory"])

    def test_failed_incoming_launch_recovers_to_empty_layout(self):
        path = self.store.root / "config/default.jsonc"
        attempts = []

        def serve(selected, endpoint, resources, app, *, managed):
            self.assertFalse(managed)
            attempts.append(selected.path)
            if len(attempts) == 1:
                return SimpleNamespace(path=self.folder / "start.jsonc"), object()
            if len(attempts) in (2, 3):
                raise OSError("workspace unavailable")
            self.assertIn("workspace unavailable", app.state.termgrid.notice)
            self.assertFalse(selected.config.panes)
            return None, endpoint

        with (patch.object(service, "INSTALL_ROOT", self.store.root), patch.object(service, "select_layout", return_value=path),
              patch.object(service, "serve_layout", side_effect=serve)):
            service.main()
        self.assertEqual(attempts, [path, self.folder / "start.jsonc", self.folder / "start.jsonc", path])

    def test_leave_resolves_reporting_without_altering_approved_text(self):
        from backend.team_instructions import InstructionGenerator
        role = self.team["members"]["Lee"]
        role.update(reportsTo="Ada", instructionSource="generated")
        self.value["agents"]["Ada"]["status"] = "on_leave"
        text = InstructionGenerator(self.value, "Alpha").render("Lee", launch=True)
        self.assertNotIn("Ada", text)
        self.assertIn("Reports to the human manager.", text)
        self.assertEqual(role["reportsTo"], "Ada")
        self.value["agents"]["Ada"]["status"] = "active"
        self.assertIn("Reports to Ada.", InstructionGenerator(self.value, "Alpha").render("Lee", launch=True))

    def test_failed_disconnect_cannot_start_next_layout(self):
        with (patch.multiple(service, INSTALL_ROOT=self.store.root, STATIC_ROOT=ROOT / "static"),
              patch.object(service, "select_layout", return_value=self.store.root / "config/default.jsonc"),
              patch("uvicorn.Server") as server):
            def interrupt(**kwargs):
                state = server.call_args.args[0].app.state.termgrid
                state.lifecycle.started()
                state.lifecycle.disconnect(state, Mock())
            server.return_value.run.side_effect = interrupt
            with self.assertRaisesRegex(RuntimeError, "disconnected"):
                service.main()
            server.assert_called_once()
        self.assertFalse(locked(service_lock_path(self.store.root)))

    def test_standalone_cannot_start_active_member(self):
        self.active()
        pane = Pane({"kind": "pane", "title": "ADA"}, None, team_root=self.store.root)
        with self.assertRaisesRegex(PaneError, "running team"):
            pane.start()
        check_availability(self.store.root, "Ada", team="Alpha")
        check_availability(self.store.root, "Unrelated")
        with self.assertRaisesRegex(TeamConflict, "member"):
            check_availability(self.store.root, "Unrelated", team="Alpha")

    def test_all_on_leave_fails_before_launch(self):
        for agent in self.value["agents"].values():
            agent["status"] = "on_leave"
        args = self.store, self.value, "Alpha", self.revision
        edit_team(*args, confirm=edit_team(*args))
        with self.assertRaisesRegex(TeamConflict, "on leave"):
            preflight_team(self.store, "Alpha")

    def prepare_services(self):
        for name in (".venv/Scripts/python.exe", "wrapper.py", "aichat/wrappers/managed.py",
                     "aichat/common/pty_bridge.py"):
            path = self.store.root.parent / "aiChat" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        self.value["agents"]["Sam"] = {"ai": "codex"}
        self.value["teams"]["Beta"] = {"members": {"Sam": {"jobTitle": "Lead"}}}
        create_team(self.store, self.value, "Beta", self.revision)

    def test_second_workspace_opens_builder_while_team_is_running(self):
        from contextlib import closing
        from backend import launch_entry

        root = self.store.root
        reservation = workspace_lock_path(root)
        reservation.parent.mkdir(parents=True, exist_ok=True)
        home = root / "config/dtu.jsonc"
        home.write_bytes((ROOT / "config/dtu.jsonc").read_bytes())
        with closing(InstanceLock(reservation)), patch.dict(launch_entry.os.environ):
            with (patch.object(launch_entry, "app_root", return_value=root),
                  patch("backend.launcher.main", return_value=0) as launch):
                self.assertEqual(launch_entry.main(["--config", str(home)]), 0)
                layout = launch.call_args.args[0]
                self.assertEqual(layout.path, home)
                self.assertEqual(layout.profile, "dtu-2")
                self.assertTrue(locked(reservation))
            self.run_two_teams()

    def test_two_managed_services_use_independent_ports(self):
        self.run_two_teams()

    def run_two_teams(self):
        self.prepare_services()
        apps, errors, threads = [], [], []
        factory = service.create_app

        def create():
            apps.append(factory())
            return apps[-1]

        def serve():
            try:
                service.main()
            except BaseException as exc:
                errors.append(exc)

        paths = [self.store.profile_folder(name) / "start.jsonc" for name in ("Alpha", "Beta")]
        with (patch.multiple(service, INSTALL_ROOT=self.store.root, STATIC_ROOT=ROOT / "static"),
              patch.object(service, "report_team_switch", return_value="ok"),
              patch.object(service.picker, "prepare", side_effect=[
                  ({"AICHAT_PORT": "52041", "DTU_CHAT_TEAM": "Alpha"}, {"port": 52041, "pid": 52041}),
                  ({"AICHAT_PORT": "52042", "DTU_CHAT_TEAM": "Beta"}, {"port": 52042, "pid": 52042})]),
              patch("backend.app_factory.start_automatic"),
              patch.object(service, "select_layout", side_effect=paths),
              patch.object(service, "create_app", side_effect=create)):
            try:
                for index in range(2):
                    thread = Thread(target=serve, daemon=True)
                    threads.append(thread)
                    thread.start()
                    deadline = time.monotonic() + 8
                    while len(apps) <= index or not apps[index].state.termgrid.layout:
                        if not thread.is_alive() or time.monotonic() >= deadline:
                            self.fail(str(errors))
                        time.sleep(0.02)
                    port = apps[index].state.termgrid.port
                    with urlopen(f"http://127.0.0.1:{port}/api/bootstrap", timeout=4) as response:
                        self.assertEqual(json.load(response)["chatPort"], 52041 + index)
                self.assertNotEqual(apps[0].state.termgrid.port, apps[1].state.termgrid.port)
                self.assertCountEqual(self.store.activation()["activeTeams"], ["Alpha", "Beta"])
                apps[1].state.termgrid.shutdown()
                threads[1].join(timeout=5)
                self.assertEqual(self.store.activation()["activeTeams"], ["Alpha"])
            finally:
                for app in reversed(apps):
                    if app.state.termgrid.shutdown:
                        app.state.termgrid.shutdown()
                for thread in threads:
                    thread.join(timeout=5)
        self.assertFalse(errors)
        self.assertFalse(self.store.activation()["activeTeams"])

    def test_loopback_shutdown_verifies_real_service_release(self):
        self.run_transitions(False)

    @unittest.skipUnless((ROOT / "tests/desktop/bin/Debug/net8.0-windows/Smoke.exe").exists(),
                         "Build tests/desktop to run the hidden WebView2 test")
    def test_hidden_builder_survives_all_team_operations(self):
        self.run_transitions(True, desktop=True)

    def test_dtu_management_launch_switch_and_stop(self):
        self.run_transitions(True)

    def test_second_workspace_deploy_switch_and_return_home(self):
        from contextlib import closing

        first = workspace_lock_path(self.store.root)
        first.parent.mkdir(parents=True, exist_ok=True)
        with closing(InstanceLock(first)), patch.dict("os.environ", DTU_HOME_SLOT="2"):
            self.run_transitions(True, slot="2")
            self.assertTrue(locked(first))
            self.assertFalse(locked(workspace_lock_path(self.store.root, "2")))

    def test_meeting_space_selected_only_when_requested(self):
        # Supply the same optional team field that Step 1 saves, after fixture creation.
        self.prepare_services()
        read = TeamStore.read

        def with_spaces(store):
            document, revision = read(store)
            for name, team in document.root.value["teams"].items():
                team["meetingSpace"] = name + " Hall"
            return document, revision

        with patch.object(TeamStore, "read", with_spaces):
            self.run_transitions(True, named=True)

    def run_transitions(self, dtu, named=False, slot="1", desktop=False):
        path = self.folder / "start.jsonc"
        if dtu:
            path = self.store.root / "config/dtu.jsonc"
            path.write_bytes((ROOT / "config/dtu.jsonc").read_bytes())
        if not named:
            self.prepare_services()
        errors, apps, events = [], [], []
        factory = service.create_app

        def create():
            apps.append(factory())
            return apps[-1]

        def serve():
            try:
                service.main()
            except BaseException as exc:
                errors.append(exc)

        async def automatic(panes):
            self.assertFalse(locked(service_lock_path(self.store.root)))
            self.assertEqual(locked(workspace_lock_path(self.store.root, slot)), dtu)
            events.append(("start", self.store.activation()["activeTeam"]))

        def stop(pane, **kwargs):
            events.append(("stop", pane.definition["title"]))

        with (socket.socket() as sock, patch.multiple(service, INSTALL_ROOT=self.store.root, STATIC_ROOT=ROOT / "static"),
              patch.object(service, "report_team_switch", return_value="ok") as register,
              patch.object(service.picker, "prepare", side_effect=[
                  ({"AICHAT_PORT": "52041", "DTU_CHAT_TEAM": "Alpha"}, {"port": 52041, "pid": 52041}),
                  ({"AICHAT_PORT": "52042", "DTU_CHAT_TEAM": "Beta"}, {"port": 52042, "pid": 52042})]),
              patch("backend.app_factory.start_automatic", side_effect=automatic),
              patch.object(Pane, "stop", stop),
              patch("backend.team_profiles.providers", return_value={"codex": True, "claude": True}),
              patch.object(service, "select_layout", return_value=path),
              patch.object(service, "claim_port", return_value=sock),
              patch.object(service, "create_app", side_effect=create)):
            sock.bind(("127.0.0.1", 0))
            base = f"http://127.0.0.1:{sock.getsockname()[1]}"
            thread = Thread(target=serve, daemon=True)
            thread.start()

            def ready(index):
                deadline = time.monotonic() + 8
                while thread.is_alive() and time.monotonic() < deadline:
                    current = 0 if dtu else index
                    if len(apps) > current and apps[current].state.termgrid.layout:
                        with urlopen(base + "/api/bootstrap", timeout=4) as response:
                            payload = json.load(response)
                            self.assertEqual(payload["chatPort"], [52041, 52042, None][index - int(dtu)])
                            if dtu:
                                spaces = payload["settings"]["workspaces"]
                                if index == 1 or (index == 2 and not named):
                                    self.assertEqual(spaces[0]["name"], "Alpha Hall" if named else "aiChat")
                                    self.assertEqual(spaces[0]["url"], "termgrid://aichat")
                                    self.assertEqual(spaces[0]["id"], payload["settings"]["activeWorkspaceId"])
                                    self.assertEqual(spaces[1]["name"], "Team Builder")
                                    return payload["sessionToken"]
                                self.assertEqual(spaces[0]["name"], "Team Builder")
                                if index in (1, 2):
                                    self.assertFalse(any(s.get("url") == "termgrid://aichat" for s in spaces))
                                    self.assertGreater(len(spaces), 1)
                                else:
                                    self.assertEqual(len(spaces), 1)
                            return payload["sessionToken"]
                    time.sleep(0.02)
                self.fail(str(errors))

            def post(token, body):
                req = Request(base + "/api/teams/transition", data=json.dumps(body).encode(),
                              headers={"Origin": base, "Content-Type": "application/json", "X-Termgrid-Token": token})
                with urlopen(req, timeout=5) as response:
                    return json.load(response)

            try:
                token = ready(0)
                if desktop:
                    import subprocess
                    with TemporaryDirectory(dir=TEMP, ignore_cleanup_errors=True) as directory:
                        result = subprocess.run(
                            [ROOT / "tests/desktop/bin/Debug/net8.0-windows/Smoke.exe",
                             str(sock.getsockname()[1]), directory, "--teams"],
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=60, capture_output=True,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr.decode())
                    return
                presence = apps[0].state.termgrid.presence
                if dtu:
                    from websockets.sync.client import connect
                    ticket = Request(base + "/api/ws-ticket", data=b'{"purpose":"presence"}',
                                     headers={"Origin": base, "Content-Type": "application/json",
                                              "X-Termgrid-Token": token})
                    with urlopen(ticket, timeout=4) as response:
                        key = json.load(response)["ticket"]
                    builder = self.enterContext(connect(
                        base.replace("http:", "ws:") + "/ws/presence?ticket=" + key, origin=base, proxy=None
                    ))
                switches = [("Alpha", "Beta"), ("Beta", None)]
                if dtu:
                    switches.insert(0, (None, "Alpha"))
                for index, (outgoing, incoming) in enumerate(switches, 1):
                    body = {"outgoing": outgoing, "incoming": incoming}
                    if named:
                        body.update(chatFirst=index == 1, meetingSpace="Forged")
                    review = post(token, body)
                    self.assertEqual(outgoing, review["outgoing"])
                    result = post(token, body | {"confirm": review})
                    self.assertEqual(result["disconnecting"], not dtu)
                    if dtu:
                        self.assertTrue(result["refreshWorkspaces"])
                        with urlopen(base + "/api/teams/deployment", timeout=4) as response:
                            progress = json.load(response)
                        if incoming:
                            self.assertEqual(progress["instance"], review["instance"])
                            self.assertEqual(len(progress["rows"]), len(review["deployment"]))
                            self.assertEqual(progress["rows"][0]["status"], "Done")
                        else:
                            self.assertIsNone(progress)
                        self.assertTrue(builder.ping().wait(2), "Builder socket disconnected")
                        self.assertEqual(len(apps), 1)
                        self.assertIs(apps[0].state.termgrid.presence, presence)
                        from urllib.error import HTTPError
                        # An empty POST avoids racing Windows closing an unread request body.
                        stale_request = Request(base + "/api/teams/transition", data=b"",
                                                headers={"Origin": base, "X-Termgrid-Token": token})
                        with self.assertRaises(HTTPError) as stale:
                            urlopen(stale_request, timeout=5)
                        self.assertEqual(stale.exception.code, 403)
                        stale.exception.close()
                    previous, token = token, ready(index)
                    self.assertNotEqual(token, previous)
                records = [json.loads(line) for log in (self.store.root / "logs").glob("*/launch.jsonl")
                           for line in log.read_text().splitlines()]
                reports = [row for row in records if row.get("dlbd") == "ok"]
                self.assertEqual(len(reports), 2)
                for row in reports:
                    for key in ("chat_ms", "lease_ms", "dlbd_ms"):
                        self.assertTrue(0 <= row[key] <= row["pre_serve_ms"])
                self.assertEqual([entry.args[0] for entry in register.call_args_list], ["Alpha", "Beta"])
                self.assertEqual(events, ([("start", None)] if dtu else []) + [("start", "Alpha"), ("stop", "Ada"), ("stop", "Lee"),
                                          ("start", "Beta"), ("stop", "Sam")] + ([] if dtu else [("start", None)]))
            finally:
                if apps and apps[-1].state.termgrid.shutdown:
                    apps[-1].state.termgrid.shutdown()
                thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual({"activeTeam": None, "activeTeams": [], "recoveryTeams": [], "recoveryRequired": False}, self.store.activation())

    def test_restarted_pane_cannot_be_stopped_with_old_review(self):
        pane = Pane({"id": "first", "title": "Ada"}, None)
        state = AppState(instance_id="aaa", panes={"first": pane}, shutdown=Mock())
        state.lifecycle.started()
        review = session_review(state)
        pane.session_generation = "changed"
        with self.assertRaises(HTTPException):
            asyncio.run(control_stop(state, force=True, reviewed=review["revision"]))
        state.shutdown.assert_not_called()
        asyncio.run(control_stop(state, force=True, reviewed=session_review(state)["revision"]))
        state.shutdown.assert_called_once()
        with self.assertRaisesRegex(PaneError, "stopping"):
            pane.start()

    def test_leave_preserves_seating_blocks_start_and_restores_profile(self):
        original = {p: p.read_bytes() for p in self.folder.iterdir()}
        before = preview(self.store, self.value, "Alpha")[2]
        self.value["agents"]["Ada"]["status"] = "on_leave"
        args = self.store, self.value, "Alpha", self.revision
        review = edit_team(*args)
        self.assertEqual({"Ada": "on_leave"}, review["availability"])
        revision = edit_team(*args, confirm=review)["revision"]
        after = preview(self.store, self.value, "Alpha")[2]
        self.assertEqual([p["rect"] for p in before], [p["rect"] for p in after])
        self.assertTrue(after[0]["onLeave"])
        self.assertNotIn('"Ada"', (self.folder / "start.jsonc").read_text(encoding="utf-8"))
        pane = Pane({"kind": "pane", "title": "ADA"}, None, team_root=self.store.root)
        with self.assertRaisesRegex(PaneError, "unavailable"):
            pane.start()
        self.value["agents"]["Ada"]["status"] = "active"
        args = self.store, self.value, "Alpha", revision
        edit_team(*args, confirm=edit_team(*args))
        self.assertEqual(original, {p: p.read_bytes() for p in self.folder.iterdir()})
        self.assertFalse((self.store.root.parent / "Temp").exists())
