import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app_factory import create_app


class ChatWorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        room = directory / "custom"
        (room / "data").mkdir(parents=True)
        self.record = room / "data/web-port-runtime.json"
        bindings = SimpleNamespace(values={"CHATROOM_DIR": str(room)})
        catalog = SimpleNamespace(bindings=bindings)
        app = create_app()
        state = app.state.termgrid
        state.port = 8791
        self.config = SimpleNamespace(catalog=catalog, workspaces=[{"type": "aiChat"}])
        state.layout = SimpleNamespace(root=directory, config=self.config)
        self.client = TestClient(app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 4321))
        self.addCleanup(self.client.close)
        self.probe = self.enterContext(patch("backend.chat_workspace.read_ready_json", new_callable=AsyncMock))

    def test_default_layout_does_not_discover_or_probe_a_running_room(self):
        self.config.workspaces = [{"name": "aiChat", "layout": {}}]
        self.record.write_text('{"port":8888}')
        self.assertNotIn("frame-src", self.client.get("/").headers["Content-Security-Policy"])
        self.assertEqual(self.client.get("/api/chat-workspace").status_code, 503)
        self.probe.assert_not_called()

    def test_only_room_frame_allowed_and_only_after_ready(self):
        self.record.write_text(json.dumps({"port": 8777, "host": "example.invalid"}))
        policy = self.client.get("/").headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertTrue(policy.endswith("frame-src http://127.0.0.1:8777"))
        self.probe.assert_not_called()
        self.probe.return_value = None
        response = self.client.get("/api/chat-workspace")
        self.assertEqual(response.json(), {"origin": "http://127.0.0.1:8777"})
        self.probe.assert_awaited_once_with("http://127.0.0.1:8777/api/ready", {"service": "dchatroom", "ready": True})
        self.assertNotIn("frame-src", response.headers["Content-Security-Policy"])
        foreign = self.client.get("/api/chat-workspace", headers={"Origin": "https://example.org"})
        self.assertEqual(foreign.status_code, 403)
        self.probe.assert_awaited_once()

    def test_missing_invalid_or_self_port_cannot_open_a_frame(self):
        for value in (None, "bad", "[]", " " * 4096 + '{"port":8888}', *(
            json.dumps({"port": port}) for port in [False, 0, 80, 8791, 65536, "8338", "8338/path"]
        )):
            if value is not None:
                self.record.write_text(value)
            self.assertNotIn("frame-src", self.client.get("/").headers["Content-Security-Policy"])
            self.assertEqual(self.client.get("/api/chat-workspace").status_code, 503)
        self.probe.assert_not_called()

    def test_unrelated_or_unavailable_listener_can_be_retried(self):
        self.record.write_text('{"port":8888}')
        self.probe.side_effect = ["wrong service", TimeoutError(), ConnectionRefusedError(), None]
        for status in (503, 503, 503, 200):
            self.assertEqual(self.client.get("/api/chat-workspace").status_code, status)
