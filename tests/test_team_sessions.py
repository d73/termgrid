"""Verify managed handoff ordering with disposable owners and no provider calls."""

import asyncio
import shutil
import socket
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend import service
from backend.api.control_routes import control_stop, session_review
from backend.instance_lock import InstanceLock
from backend.panes import Pane, PaneError
from backend.team_edits import edit_team
from backend.team_profiles import create_team, preflight_team, preview
from backend.team_sessions import transition
from backend.team_store import TeamConflict, TeamStore, check_availability
from tests._test_paths import ROOT, TEMP


class SessionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))).resolve() / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        self.store = TeamStore(root)
        self.team = {"members": {"Ada": {"jobTitle": "Lead"}, "Lee": {"jobTitle": "Reviewer"}}}
        self.value = {"version": 1, "agents": {"Ada": {"ai": "claude"}, "Lee": {"ai": "codex"}},
                      "teams": {"Alpha": self.team}}
        result = create_team(self.store, self.value, "Alpha", "new")
        self.revision = result["revision"]
        self.folder = Path(result["path"]).parent

    def active(self):
        self.lock = InstanceLock(self.store.activation_lock)
        self.addCleanup(lambda: self.lock.close() if self.lock else None)
        self.store.owner.write_text('{"team":"Alpha"}', encoding="utf-8")
        self.current = Mock(instance_id="aaa")
        self.current.request.return_value = {"revision": "a" * 64, "panes": [{"name": "Ada", "status": "running"}]}
        self.enterContext(patch("backend.instance.Profile.find", return_value=self.current))
        self.stop = self.enterContext(patch("backend.control.stop_instance"))
        self.check = self.enterContext(patch("backend.team_sessions.preflight_team"))
        self.launch = self.enterContext(patch("backend.team_sessions.launch_team", return_value={"port": 8890}))

    def release(self, *_args, **_kwargs):
        self.store.owner.unlink()
        self.lock.close()
        self.lock = None

    def test_preflight_and_review_before_shutdown(self):
        self.active()
        review = transition(self.store, "Alpha", "Beta")
        self.check.assert_called_once_with(self.store, "Beta")
        self.stop.assert_not_called()
        self.launch.assert_not_called()
        self.current.request.return_value = {"revision": "b" * 64, "panes": []}
        with self.assertRaises(TeamConflict):
            transition(self.store, "Alpha", "Beta", confirm=review)
        self.stop.assert_not_called()
        self.check.side_effect = ValueError("missing CLI")
        with self.assertRaisesRegex(ValueError, "missing CLI"):
            transition(self.store, "Alpha", "Beta")
        self.stop.assert_not_called()
        self.assertEqual("Alpha", self.store.activation()["activeTeam"])

    def test_self_stop_and_failed_shutdown_block_switch(self):
        self.active()
        with self.assertRaisesRegex(TeamConflict, "separate"):
            transition(self.store, "Alpha", None, caller="aaa")
        review = transition(self.store, "Alpha", "Beta")
        with self.assertRaisesRegex(TeamConflict, "verify"):
            transition(self.store, "Alpha", "Beta", confirm=review)
        self.launch.assert_not_called()
        self.stop.side_effect = RuntimeError("stop timed out")
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            transition(self.store, "Alpha", "Beta", confirm=review)
        self.launch.assert_not_called()

    def test_switch_waits_for_release(self):
        self.active()
        review = transition(self.store, "Alpha", "Beta")
        self.stop.side_effect = self.release

        def start(store, name):
            self.assertEqual("Beta", name)
            self.assertIsNone(store.activation()["activeTeam"])
            return {"port": 8890}

        self.launch.side_effect = start
        self.assertEqual({"port": 8890}, transition(self.store, "Alpha", "Beta", confirm=review))
        self.stop.assert_called_once_with(self.current, force=True, reviewed="a" * 64)

    def test_stop_only_keeps_roster(self):
        self.active()
        review = transition(self.store, "Alpha", None)
        self.stop.side_effect = self.release
        self.assertEqual({"activeTeam": None}, transition(self.store, "Alpha", None, confirm=review))
        self.launch.assert_not_called()
        self.assertEqual(self.value, self.store.snapshot()["directory"])

    def test_standalone_cannot_start_active_member(self):
        self.active()
        pane = Pane({"kind": "pane", "title": "ADA"}, None, team_root=self.store.root)
        with self.assertRaisesRegex(PaneError, "running team"):
            pane.start()
        check_availability(self.store.root, "Ada", team="Alpha")
        check_availability(self.store.root, "Unrelated")

    def test_all_on_leave_fails_before_launch(self):
        for agent in self.value["agents"].values():
            agent["status"] = "on_leave"
        args = self.store, self.value, "Alpha", self.revision
        edit_team(*args, confirm=edit_team(*args))
        with self.assertRaisesRegex(TeamConflict, "on leave"):
            preflight_team(self.store, "Alpha")

    def test_loopback_shutdown_verifies_real_service_release(self):
        for name in (".venv/Scripts/python.exe", "wrapper.py", "aichat/wrappers/wrapper_pty.py",
                     "aichat/common/pty_bridge.py", "aichat/wrappers/pty_activity.py"):
            path = self.store.root.parent / "aiChat" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        app = service.create_app()
        errors = []

        def serve():
            try:
                service.main()
            except BaseException as exc:
                errors.append(exc)

        with (socket.socket() as sock, patch.multiple(service, ROOT=self.store.root, WEB=ROOT / "static"),
              patch("backend.app_factory.start_automatic"),
              patch.object(service, "select_layout", return_value=self.folder / "start.jsonc"),
              patch.object(service, "claim_port", return_value=sock),
              patch.object(service, "create_app", return_value=app)):
            sock.bind(("127.0.0.1", 0))
            thread = Thread(target=serve, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 5
                while not app.state.termgrid.control_token and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertFalse(errors, errors)
                review = transition(self.store, "Alpha", None)
                self.assertEqual(["Ada", "Lee"], [p["name"] for p in review["sessions"]["panes"]])
                transition(self.store, "Alpha", None, confirm=review)
            finally:
                if app.state.termgrid.shutdown:
                    app.state.termgrid.shutdown()
                thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, errors)
        self.assertEqual({"activeTeam": None, "recoveryRequired": False}, self.store.activation())

    def test_restarted_pane_cannot_be_stopped_with_old_review(self):
        pane = Pane({"id": "first", "title": "Ada"}, None)
        state = SimpleNamespace(instance_id="aaa", panes={"first": pane}, shutdown=Mock())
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
