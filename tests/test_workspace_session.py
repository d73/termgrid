"""Failures during a team change must leave one usable Builder and no overlapping teams."""

import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from backend.app_state import AppState
from backend.deployment import Deployment, plan
from backend.service import close_owned_chat
from backend.team_store import TeamConflict
from backend.workspace_session import WorkspaceSession


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = AppState()
        self.app = SimpleNamespace(state=SimpleNamespace(termgrid=self.home))
        self.host = WorkspaceSession(self.app, object(), Mock())
        self.home.workspace = self.host

    def test_deployment_uses_profile_names_and_only_automatic_terminals(self):
        config = SimpleNamespace(
            workspaces=[{"name": "Leadership", "layout": {"a": {}, "b": {}}},
                        {"name": "Peons", "layout": {"c": {}}}],
            panes=[{"id": "a", "title": "Leader", "autoStart": True},
                   {"id": "b", "title": "Manual"},
                   {"id": "c", "title": "Worker", "autoStart": True}])
        steps = plan(config, "Danger Room", "Previous")
        progress = Deployment(steps, "test")
        self.assertEqual(steps[1]["label"], "Stop Previous")
        progress.checking_profile()
        self.assertEqual(steps[progress.index + 1]["label"], "Connect to Danger Room")
        self.assertEqual(steps[-2]["label"], "Start Leadership workspace")
        self.assertEqual(steps[-1]["label"], "Start Peons workspace")
        progress.index = len(steps)
        self.home.panes = {"a": SimpleNamespace(status="running"), "c": SimpleNamespace(status="starting")}
        rows = progress.snapshot(self.home)["rows"]
        self.assertEqual([r["status"] for r in rows[-2:]], ["Done", "Running"])
        self.home.panes["c"].status = "failed"
        self.assertEqual(progress.snapshot(self.home)["rows"][-1]["status"], "Failed")

    async def test_failed_start_releases_partial_setup_and_allows_retry(self):
        released = Mock()

        @contextmanager
        def resources(*args, **kwargs):
            try:
                raise RuntimeError("startup failed")
                yield
            finally:
                released()

        self.host.resources = resources
        self.host.reserve(self.home)
        result = await self.host.change(object())
        self.assertTrue(result["refreshWorkspaces"])
        self.assertIn("startup failed", self.home.notice)
        released.assert_called_once()
        self.assertIs(self.app.state.termgrid, self.home)
        self.host.reserve(self.home)
        with self.assertRaises(TeamConflict):
            self.host.reserve(self.home)

    async def test_failed_stop_blocks_the_next_start(self):
        outgoing = AppState()
        self.app.state.termgrid = outgoing
        self.host.team = AsyncMock()
        self.host.team.aclose.side_effect = RuntimeError("still running")
        self.host.reserve(outgoing)
        await self.host.change(object())
        self.host.resources.assert_not_called()
        self.assertIn("still running", self.home.notice)
        self.assertIs(self.app.state.termgrid, self.home)
        with self.assertRaises(TeamConflict):
            self.host.reserve(self.home)

    def test_chat_shutdown_verifies_server_pid_and_waits_for_launcher(self):
        child = Mock(pid=10)
        child.poll.return_value = None
        runtime = object()
        with patch("backend.team_controls.stop_chat") as stop:
            close_owned_chat(runtime, child, {"pid": 11})
            stop.assert_called_once_with(runtime, expected_pid=11)
        child.wait.assert_called_once()
        child.terminate.assert_not_called()

    def test_closed_listener_waits_for_exit(self):
        child = Mock()
        child.poll.return_value = None
        failure = TeamConflict("unavailable")
        failure.__cause__ = ConnectionRefusedError()
        with (patch("backend.team_controls.stop_chat", side_effect=failure),
              patch("backend.service.recover_owned_chat") as recover):
            runtime = object()
            close_owned_chat(runtime, child, {"pid": 11})
            recover.assert_called_once_with(runtime, child, {"pid": 11}, force=False)
        child.wait.assert_called_once()
        child.terminate.assert_not_called()

    def test_rejected_shutdown_does_not_escalate(self):
        child = Mock()
        child.poll.return_value = None
        with (patch("backend.team_controls.stop_chat", side_effect=TeamConflict("wrong profile")),
              self.assertRaises(TeamConflict)):
            close_owned_chat(object(), child, {"pid": 11})
        child.wait.assert_not_called()

    def test_stalled_chat_only_stops_verified_tree(self):
        import subprocess
        from contextlib import nullcontext

        endpoint = {"pid": 11, "port": 3456, "mcp_port": 3457}
        env = {"DTU_CHAT_HOME": "example", "DTU_CHAT_ID": "team"}
        for matches in (False, True):
            child = Mock(pid=10)
            child.poll.return_value = None
            child.wait.side_effect = [subprocess.TimeoutExpired("chat", 5), 1]
            owner = dict(endpoint, pid=11 if matches else 12)
            with (self.subTest(matches=matches),
                  patch("backend.team_controls.stop_chat"),
                  patch("backend.chat_profile.chat_environment", return_value=env),
                  patch("backend.chat_recovery.verified_owner", return_value=nullcontext((1, owner))),
                  patch("backend.chat_recovery.owns_file", return_value=True),
                  patch("backend.picker.locked", return_value=False),
                  patch("backend.service.subprocess.run") as kill):
                if matches:
                    close_owned_chat(Mock(), child, endpoint)
                    self.assertEqual(kill.call_args.args[0][1:], ["/T", "/F", "/PID", "10"])
                    self.assertEqual(child.wait.call_count, 2)
                else:
                    with self.assertRaises(RuntimeError):
                        close_owned_chat(Mock(), child, endpoint)
                    kill.assert_not_called()

    def test_failed_startup_stops_launcher_tree_before_endpoint(self):
        child = Mock(pid=10)
        child.poll.return_value = None
        with patch("backend.service.subprocess.run") as kill:
            close_owned_chat(object(), child, None)
        self.assertEqual(kill.call_args.args[0][1:], ["/T", "/F", "/PID", "10"])
        child.wait.assert_called_once_with(timeout=5)
        child.terminate.assert_not_called()
