import asyncio
import tempfile
import threading
import time
import unittest
from collections import deque
from pathlib import Path
from queue import Empty, Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from backend import service

if __package__:
    from ._test_paths import TEMP
    from .layout_fixture import write_pane_layout
else:
    from _test_paths import TEMP
    from layout_fixture import write_pane_layout


class ServiceSecurityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=TEMP)
        self.addCleanup(temporary.cleanup)
        old_data = service.DATA
        service.DATA = Path(temporary.name)
        self.addCleanup(setattr, service, "DATA", old_data)
        self.enterContext(patch.object(service, 'PORT', 8791))
        layout = write_pane_layout(service.DATA, port=8791)
        self.enterContext(patch.dict("os.environ", {"TERMGRID_INSTANCE_CONFIG": str(layout)}))
        self.client = TestClient(service.app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 12345))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.origin = {"Origin": "http://127.0.0.1:8791"}
        self.token = self.client.get("/api/bootstrap").json()["sessionToken"]
        self.auth = self.origin | {"X-Termgrid-Token": self.token}

    def test_writes_need_origin_and_token(self):
        self.assertEqual(self.client.post("/api/ws-ticket", json={"purpose": "presence"}).status_code, 403)
        self.assertEqual(
            self.client.post("/api/ws-ticket", headers=self.origin, json={"purpose": "presence"}).status_code, 403
        )
        self.assertEqual(
            self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).status_code, 200
        )
        self.assertEqual(self.client.get("/api/bootstrap", headers={"Host": "evil:8791"}).status_code, 403)

    def exact_pane(self):
        pane = service.Pane({"id": "exact"}, None, instance_id=service.INSTANCE_ID)
        pane.session_generation = "first-session"
        pane.process = Mock()
        pane.process.isalive.return_value = True
        pane.job = Mock()
        service.PANES["exact"] = pane
        self.addCleanup(service.PANES.pop, "exact", None)
        self.enterContext(patch.object(service, "CONTROL_TOKEN", "fixture-control-token"))
        headers = {"X-Control-Token": "fixture-control-token"}
        expected = {"instanceId": service.INSTANCE_ID, "sessionGeneration": pane.session_generation}
        return pane, headers, expected

    def test_exact_pane_stop_requires_control_auth_and_matching_session(self):
        pane, headers, expected = self.exact_pane()
        path = "/api/control/panes/exact"
        self.assertEqual(self.client.get(path, headers=self.auth).status_code, 403)
        self.assertEqual(self.client.post(path + "/stop", headers=self.auth, json=expected).status_code, 403)
        self.assertEqual(self.client.get(path, headers=headers).json(),
                         expected | {"paneId": "exact", "running": True})
        for wrong in (expected | {"instanceId": "another-instance"},
                      expected | {"sessionGeneration": "old-session"},
                      {"instanceId": service.INSTANCE_ID}):
            self.assertEqual(self.client.post(path + "/stop", headers=headers, json=wrong).status_code, 409)
        pane.job.close.assert_not_called()

    def test_exact_pane_stop_checks_process_even_when_pane_reports_stopped(self):
        pane, headers, expected = self.exact_pane()
        self.assertEqual(pane.status, "stopped")

        def exit_process():
            self.assertTrue(pane.action_gate.locked())
            pane.process.isalive.return_value = False

        pane.job.close.side_effect = exit_process
        path = "/api/control/panes/exact"
        response = self.client.post(path + "/stop", headers=headers, json=expected)
        self.assertEqual(response.json(), {"outcome": "stopped"})
        self.assertIs(service.PANES["exact"], pane)
        self.assertFalse(self.client.get(path, headers=headers).json()["running"])
        response = self.client.post(path + "/stop", headers=headers, json=expected)
        self.assertEqual(response.json(), {"outcome": "already_exited"})
        pane.job.close.assert_called_once_with()

    def test_exact_pane_stop_refuses_unowned_process_and_reports_timeout(self):
        pane, headers, expected = self.exact_pane()
        job, pane.job = pane.job, None
        path = "/api/control/panes/exact/stop"
        denied = self.client.post(path, headers=headers, json=expected)
        self.assertEqual(denied.status_code, 409)
        pane.job = job
        with patch.object(service, "wait_for_session_exit", new=AsyncMock(return_value=False)):
            response = self.client.post(path, headers=headers, json=expected)
        self.assertEqual(response.status_code, 504)
        self.assertTrue(pane.process.isalive())
        job.close.assert_called_once_with()

    def test_presence_shutdown_still_runs_by_default(self):
        with (patch.dict("os.environ", {"TERMGRID_PROFILE": "ai", "TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER": "0"}),
              patch.object(service.asyncio, "sleep", new_callable=AsyncMock),
              patch.object(service.PRESENCE, "expired", return_value=True),
              patch.object(service, "SHUTDOWN", new_callable=Mock) as shutdown):
            asyncio.run(service.presence_watch())
        shutdown.assert_called_once_with()

    def test_opt_in_ai_lifetime_skips_presence_shutdown(self):
        with (patch.object(service, "LAYOUT", SimpleNamespace(config=SimpleNamespace(keep_running_without_browser=True))),
              patch.object(service, "SHUTDOWN", new_callable=Mock) as shutdown):
            asyncio.run(service.presence_watch())
        shutdown.assert_not_called()

    def test_presence_ticket_is_single_use(self):
        ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).json()["ticket"]
        with self.client.websocket_connect("ws://127.0.0.1:8791/ws/presence?ticket=" + ticket, headers=self.origin):
            self.assertTrue(service.PRESENCE.sockets)
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect):  # noqa: SIM117
            with self.client.websocket_connect("ws://127.0.0.1:8791/ws/presence?ticket=" + ticket, headers=self.origin):
                pass

    def test_focus_transfer_waits_for_prior_input(self):
        entered, release, transferred = threading.Event(), threading.Event(), threading.Event()

        class Pane:
            clients = set()
            owner = None
            buffer = deque()
            input_gate = asyncio.Lock()
            status = "running"
            exit_code = None

            def write(self, data):
                entered.set()
                release.wait(3)

        pane = Pane()
        service.PANES["test"] = pane
        self.addCleanup(service.PANES.pop, "test", None)
        tickets = [
            self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": "test"}).json()["ticket"]
            for _ in range(2)
        ]
        address = "ws://127.0.0.1:8791/ws/term/test?ticket="
        with (
            self.client.websocket_connect(address + tickets[0], headers=self.origin) as first,
            self.client.websocket_connect(address + tickets[1], headers=self.origin) as second,
        ):
            self.assertEqual(first.receive_json(), {"inputOwner": True})
            self.assertEqual(first.receive_json(), {"replayEnd": True})
            self.assertEqual(second.receive_json(), {"inputOwner": False})
            self.assertEqual(second.receive_json(), {"replayEnd": True})
            first.send_json({"focus": True})
            self.assertTrue(first.receive_json()["inputOwner"])
            self.assertFalse(second.receive_json()["inputOwner"])
            first.send_bytes(b"x")
            self.assertTrue(entered.wait(2))
            second.send_json({"focus": True})

            def receive_transfer():
                if second.receive_json().get("inputOwner"):
                    transferred.set()

            reader = threading.Thread(target=receive_transfer, daemon=True)
            reader.start()
            try:
                time.sleep(0.1)
                self.assertFalse(transferred.is_set())
            finally:
                release.set()
                reader.join(3)
            self.assertTrue(transferred.is_set())

    def test_reconnect_replays_output_then_reports_prior_exit(self):
        class ExitedPane:
            clients = set()
            owner = None
            buffer = deque([b"last output"])
            input_gate = asyncio.Lock()
            status = "exited"
            exit_code = 17

        service.PANES["test"] = ExitedPane()
        self.addCleanup(service.PANES.pop, "test", None)
        ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": "test"}).json()["ticket"]
        with self.client.websocket_connect(
            "ws://127.0.0.1:8791/ws/term/test?ticket=" + ticket, headers=self.origin
        ) as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": False})
            self.assertEqual(ws.receive_bytes(), b"last output")
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
            self.assertEqual(ws.receive_json(), {"exit": 17})

    def test_unbridged_pane_streams_replays_resizes_and_restarts_without_screen_model(self):
        def make_process():
            pending = Queue()
            process = Mock(exitstatus=0, fileobj=None, _server=None)
            stopped = threading.Event()

            def finish():
                stopped.set()
                pending.put(None)

            def read(_size):
                try:
                    chunk = pending.get(timeout=10)
                except Empty:
                    raise EOFError from None
                if chunk is None:
                    raise EOFError
                return chunk

            process.read.side_effect = read
            process.isalive.side_effect = lambda: not stopped.is_set()
            process.wait.side_effect = stopped.wait
            process.sendintr.side_effect = finish
            job = Mock()
            job.close.side_effect = finish
            return (process, job, Mock()), pending

        self.enterContext(patch.object(service, "LAYOUT", None))
        definition = {"id": "test", "title": "Test", "role": "shell", "command": ["test"], "cwd": "."}
        first, first_output = make_process()
        second, second_output = make_process()
        self.addCleanup(second[1].close)
        self.addCleanup(first[1].close)
        self.enterContext(patch("backend.winjob.spawn_gated_pty", side_effect=[first, second]))
        constructor = self.enterContext(patch("backend.panes.ScreenModel"))

        async def register():
            pane = service.Pane(definition, asyncio.get_running_loop(), spawn=Mock())
            service.PANES["test"] = pane
            return pane

        pane = self.client.portal.call(register)
        self.addCleanup(service.PANES.pop, "test", None)

        def connect():
            ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": "test"}).json()["ticket"]
            return self.client.websocket_connect(
                "ws://127.0.0.1:8791/ws/term/test?ticket=" + ticket, headers=self.origin,
            )

        self.assertEqual(self.client.post("/api/panes/test/start", headers=self.auth).status_code, 200)
        with connect() as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
            first_output.put("first ")
            first_output.put("session")
            self.assertEqual(ws.receive_bytes(), b"first ")
            self.assertEqual(ws.receive_bytes(), b"session")
            ws.send_json({"resize": [80, 24]})
            ws.send_json({"focus": True})
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            first[0].setwinsize.assert_called_once_with(24, 80)
        with connect() as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            self.assertEqual(ws.receive_bytes(), b"first ")
            self.assertEqual(ws.receive_bytes(), b"session")
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
        self.assertEqual(self.client.post("/api/panes/test/restart", headers=self.auth).status_code, 200)
        with connect() as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
            second_output.put("second session")
            self.assertEqual(ws.receive_bytes(), b"second session")
        self.assertIsNone(pane.screen)
        constructor.assert_not_called()


    def test_bootstrap_ignores_corrupt_sidecar(self):
        path = service.DATA / "settings.json"
        path.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.client.get("/api/bootstrap").json()["settings"]["version"], 1)
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.assertFalse(path.with_suffix(".json.bad").exists())

    def test_reordering_workspaces_without_selection_preserves_it_after_relaunch(self):
        boot = self.client.get("/api/bootstrap").json()
        original = boot["settings"]["activeWorkspaceId"]
        other = {"id": "second", "name": "Second", "layout": {}, "maximized": None}
        settings = boot["settings"]
        settings["workspaces"].append(other)
        del settings["activeWorkspaceId"]
        added = self.client.put("/api/settings", headers=self.auth, json={
            "settings": settings, "revision": boot["revision"],
        })
        self.assertEqual(added.status_code, 200, added.text)
        self.assertNotIn('"activeWorkspace"', (service.DATA / "test.jsonc").read_text(encoding="utf-8"))
        settings["workspaces"].reverse()
        reordered = self.client.put("/api/settings", headers=self.auth, json={
            "settings": settings, "revision": added.json()["revision"],
        })
        self.assertEqual(reordered.status_code, 200, reordered.text)
        self.assertEqual(reordered.json()["settings"]["activeWorkspaceId"], original)

        self.client.__exit__(None, None, None)
        with TestClient(service.app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 12345)) as relaunched:
            restored = relaunched.get("/api/bootstrap").json()
            self.assertEqual(restored["settings"]["activeWorkspaceId"], original)
            self.assertEqual(restored["settings"]["workspaces"][0]["id"], "second")
            selected = relaunched.put("/api/settings", headers=self.auth, json={
                "settings": restored["settings"] | {"activeWorkspaceId": "second"},
                "revision": restored["revision"],
            })
            self.assertEqual(selected.status_code, 200, selected.text)
            self.assertEqual(selected.json()["settings"]["activeWorkspaceId"], "second")
            remaining = selected.json()["settings"]
            remaining["workspaces"].pop(0)
            del remaining["activeWorkspaceId"]
            removed = relaunched.put("/api/settings", headers=self.auth, json={
                "settings": remaining, "revision": selected.json()["revision"],
            })
            self.assertEqual(removed.status_code, 200, removed.text)
            self.assertEqual(removed.json()["settings"]["activeWorkspaceId"], original)
