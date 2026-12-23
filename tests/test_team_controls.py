"""Current-team controls, without contacting a live server."""
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from backend.app_state import AppState
from backend.shutdown_progress import TeamInfo
from backend.team_controls import TeamConflict, stop_chat, team_action


class TeamControls(IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path.cwd()
        path = root.parent / "profiles/Example [team-1234567890abcdefabcd]/TermGrid/start.jsonc"
        self.runtime = SimpleNamespace(root=root, path=path, chat_port=2345, project="local",
                                       meeting_space="room", check_disk=Mock())
        self.state = AppState(layout=self.runtime, shutdown=Mock())
        self.state.lifecycle.started()
        self.socket = AsyncMock()
        self.state.restart_clients.add(self.socket)

    async def test_reload_only_notifies_this_instance(self):
        await team_action(self.state, {"action": "reload", "team": "Example"})
        self.socket.send_json.assert_awaited_once_with({"type": "team_action", "action": "reload"})
        self.state.shutdown.assert_not_called()

    async def test_reject_other_team_and_stale_review(self):
        with patch("backend.team_controls.stop_chat") as stop:
            with self.assertRaises(ValueError):
                await team_action(self.state, {"action": "shutdown", "team": "Other"})
            with self.assertRaises(TeamConflict):
                await team_action(self.state, {"action": "restart", "team": "Example", "confirm": "old"})
            stop.assert_not_called()
            self.state.shutdown.assert_not_called()

    async def run_action(self, action):
        body = {"action": action, "team": "Example"}
        with patch("backend.team_controls.stop_chat") as stop, patch("backend.picker.locked", return_value=False):
            review = await team_action(self.state, body)
            stop.assert_not_called()
            await team_action(self.state, dict(body, confirm=review["revision"]))
            stop.assert_called_once_with(self.runtime)
            self.state.shutdown.assert_called_once()
            self.state.lifecycle.verify_exit([])
            return self.state.lifecycle.next_layout()

    async def test_mounted_shared_chat_stays_running(self):
        self.state.workspace = Mock()
        self.state.progress.metadata = TeamInfo("Example", "Room", 123, False, "team.lock", "profile.lock")
        body = {"action": "shutdown", "team": "Example"}
        with patch("backend.team_controls.stop_chat") as stop, patch.object(self.state.progress, "start"):
            review = await team_action(self.state, body)
            await team_action(self.state, dict(body, confirm=review["revision"]))
            stop.assert_not_called()
            self.state.shutdown.assert_called_once()

    async def test_restart_same_profile(self):
        with patch("backend.team_controls.LayoutRuntime") as layout:
            target = await self.run_action("restart")
            layout.assert_called_once_with(self.runtime.path, self.runtime.root, allow_missing_workspaces=True)
            self.assertIs(target, layout.return_value)
            self.assertEqual(target.project, self.runtime.project)

    async def test_shutdown_has_no_replacement(self):
        self.assertIsNone(await self.run_action("shutdown"))

    def test_refuse_reused_port(self):
        env = {"DTU_CHAT_HOME": "example", "DTU_CHAT_ID": "one"}
        endpoint = {"port": 2345, "pid": 5, "mcp_port": 2346}
        with (patch("backend.team_controls.chat_environment", return_value=env),
              patch("backend.picker.endpoint_from", return_value=endpoint),
              patch("http.client.HTTPConnection") as client):
            page, ready = Mock(status=200), Mock(status=200)
            page.read.return_value = b'window.__SESSION_TOKEN__="' + b'0' * 64 + b'"'
            ready.read.return_value = b'{"service":"aichat","profile":"two","pid":5,"ready":true,"mcp_port":2346}'
            client.return_value.getresponse.side_effect = [page, ready]
            with self.assertRaises(TeamConflict):
                stop_chat(self.runtime)
            self.assertEqual([call.args[0] for call in client.return_value.request.call_args_list], ["GET", "GET"])
