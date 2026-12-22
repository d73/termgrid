import asyncio
import sys
import tempfile
import threading
import time
import unittest
from collections import deque
from pathlib import Path
from queue import Empty, Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import service
from backend import pane_autostart as startup
from backend.app_factory import presence_watch
from backend.pane_connections import PaneConnections
from backend.panes import Pane, PaneError
from backend.quota_pause import ClaudeHookEvent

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
        self.directory = Path(temporary.name)
        self.app = service.create_app()
        self.state = self.app.state.termgrid
        self.state.port = 8791
        layout = write_pane_layout(self.directory, port=8791)
        self.enterContext(patch.dict("os.environ", {"TERMGRID_INSTANCE_CONFIG": str(layout)}))
        self.client = TestClient(self.app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 12345))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.origin = {"Origin": "http://127.0.0.1:8791"}
        self.token = self.client.get("/api/bootstrap").json()["sessionToken"]
        self.auth = self.origin | {"X-Termgrid-Token": self.token}

    def test_restart_waits_five_seconds_and_notifies_both_presence_windows(self):
        def presence():
            ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).json()
            url = "ws://127.0.0.1:8791/ws/presence?ticket=" + ticket["ticket"]
            return self.client.websocket_connect(url, headers=self.origin)

        self.state.control_token = "fixture-control-token"
        self.state.shutdown = Mock()
        headers = {"X-Control-Token": self.state.control_token}
        with presence() as first, presence() as second:
            start = time.monotonic()
            response = self.client.post("/api/control/stop?restarting=true&force=true", headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertGreaterEqual(time.monotonic() - start, 5)
            for socket in (first, second):
                frames = [socket.receive_json() for _ in range(5)]
                self.assertEqual([frame["seconds"] for frame in frames], [5, 4, 3, 2, 1])
                self.assertTrue(all(frame["title"] == "TermGrid" for frame in frames))
        self.state.shutdown.assert_called_once()

    def test_all_routers_reject_foreign_host_and_origin(self):
        for method, path in (("GET", "/api/control/status"), ("PUT", "/api/settings"),
                             ("POST", "/api/panes"), ("POST", "/api/ws-ticket")):
            for invalid in ({"Host": "other:8791"}, {"Origin": "http://other:8791"}):
                with self.subTest(path=path, invalid=invalid):
                    response = self.client.request(method, path, headers=self.auth | invalid, json={})
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json(), {"error": "invalid host or origin"})

    def test_invalid_ticket_fields_are_rejected(self):
        for invalid in ([], {}, None, False):
            response = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": invalid})
            self.assertEqual(response.status_code, 404)

    def test_writes_need_origin_and_token(self):
        self.assertEqual(self.client.post("/api/ws-ticket", json={"purpose": "presence"}).status_code, 403)
        self.assertEqual(
            self.client.post("/api/ws-ticket", headers=self.origin, json={"purpose": "presence"}).status_code, 403
        )
        self.assertEqual(
            self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).status_code, 200
        )
        self.assertEqual(self.client.get("/api/bootstrap", headers={"Host": "evil:8791"}).status_code, 403)

    def test_two_apps_isolate_layout_panes_http_websocket_and_control(self):
        peer_directory = self.directory / "peer"
        peer_directory.mkdir()
        peer_layout = write_pane_layout(peer_directory, [
            {"id": "peer-pane", "title": "Peer pane", "command": [sys.executable]},
        ], port=8792, profile="peer")
        peer_app = service.create_app()
        peer_state = peer_app.state.termgrid
        peer_state.selected_layout = service.LayoutRuntime(peer_layout, service.INSTALL_ROOT)
        peer_state.port = 8792
        peer_state.control_token = "fixture-peer-control-token"
        peer_state.shutdown = Mock()
        self.state.control_token = "fixture-control-token"
        self.state.shutdown = Mock()
        base_url = "http://127.0.0.1:8792"
        peer_origin = {"Origin": base_url}
        peer_control = {"X-Control-Token": peer_state.control_token}

        with TestClient(peer_app, base_url=base_url, client=("127.0.0.1", 12345)) as peer:
            first_boot = self.client.get("/api/bootstrap").json()
            peer_boot = peer.get("/api/bootstrap").json()
            self.assertEqual(first_boot["panes"], [])
            self.assertEqual([pane["id"] for pane in peer_boot["panes"]], ["peer-pane"])
            self.assertEqual(peer_boot["profile"], "peer")
            self.assertNotEqual(first_boot["profile"], peer_boot["profile"])
            self.assertNotEqual(self.token, peer_boot["sessionToken"])
            self.assertEqual(peer.get("/api/health", headers={"Host": "127.0.0.1:8791"}).status_code, 403)

            heartbeat = {"clientId": "isolated"}
            peer_auth = peer_origin | {"X-Termgrid-Token": peer_boot["sessionToken"]}
            self.assertEqual(peer.post("/api/heartbeat", json=heartbeat, headers=peer_auth).status_code, 200)
            self.assertEqual(peer.post("/api/heartbeat", json=heartbeat,
                                       headers=peer_origin | {"X-Termgrid-Token": self.token}).status_code, 403)
            self.assertNotIn("isolated", self.state.presence.heartbeats)

            issued = self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"})
            socket_path = "/ws/presence?ticket=" + issued.json()["ticket"]
            with self.assertRaises(WebSocketDisconnect) as rejection:
                with peer.websocket_connect("ws://127.0.0.1:8792" + socket_path, headers=peer_origin):
                    self.fail("The peer accepted another app's ticket")
            self.assertEqual(rejection.exception.code, 1008)
            with self.client.websocket_connect("ws://127.0.0.1:8791" + socket_path, headers=self.origin):
                self.assertTrue(self.state.presence.sockets)
                self.assertFalse(peer_state.presence.sockets)

            first_control = {"X-Control-Token": self.state.control_token}
            self.assertEqual(peer.get("/api/control/status", headers=first_control).status_code, 403)
            first_status = self.client.get("/api/control/status", headers=first_control).json()
            peer_status = peer.get("/api/control/status", headers=peer_control).json()
            self.assertNotEqual(first_status["instanceId"], peer_status["instanceId"])
            self.assertEqual(peer_status["port"], 8792)
            self.assertEqual(peer_status["layoutPath"], str(peer_layout))
            wrong_instance = {"instanceId": first_status["instanceId"], "sessionGeneration": "fixture"}
            self.assertEqual(peer.post("/api/control/panes/peer-pane/stop", headers=peer_control,
                                       json=wrong_instance).json(), {"detail": "TermGrid instance changed"})
            peer_state.panes["peer-pane"].lifecycle.running()
            self.assertEqual(peer.post("/api/control/stop", headers=peer_control).status_code, 409)
            peer_state.shutdown.assert_not_called()
            self.assertEqual(peer.post("/api/control/stop?force=true", headers=peer_control).json(), {"ok": True})
            peer_state.shutdown.assert_called_once_with()
            self.state.shutdown.assert_not_called()

        self.assertIsNone(peer_state.layout)
        self.assertEqual(self.client.get("/api/bootstrap").json(), first_boot)

    def exact_pane(self):
        pane = Pane({"id": "exact"}, None, instance_id=self.state.instance_id)
        pane.session_generation = "first-session"
        pane.process = Mock()
        pane.process.isalive.return_value = True
        pane.job = Mock()
        self.state.panes["exact"] = pane
        self.addCleanup(self.state.panes.pop, "exact", None)
        self.enterContext(patch.object(self.state, "control_token", "fixture-control-token"))
        headers = {"X-Control-Token": "fixture-control-token"}
        expected = {"instanceId": self.state.instance_id, "sessionGeneration": pane.session_generation}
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
                      {"instanceId": self.state.instance_id}):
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
        self.assertIs(self.state.panes["exact"], pane)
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
        with patch("backend.panes.wait_for_process_exit", new=AsyncMock(return_value=False)):
            response = self.client.post(path, headers=headers, json=expected)
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["detail"], "Pane process exit could not be confirmed")
        self.assertTrue(pane.process.isalive())
        job.close.assert_called_once_with()

    def test_exact_stop_preserves_bridge_and_job_timeouts(self):
        pane, headers, expected = self.exact_pane()
        pane.bridge = bridge = Mock(close=AsyncMock())
        pane.bridge_env = {"fixture": "bridge"}

        async def wait_for_exit(process, seconds):
            self.assertIs(process, pane.process)
            return seconds == 5

        with (patch("backend.panes.wait_for_process_exit", side_effect=wait_for_exit) as wait,
              patch("backend.panes.asyncio.wait_for", wraps=asyncio.wait_for) as bounded):
            response = self.client.post("/api/control/panes/exact/stop", headers=headers, json=expected)
        self.assertEqual(response.json(), {"outcome": "stopped"})
        self.assertEqual(wait.await_args_list, [call(pane.process, 2), call(pane.process, 5)])
        self.assertEqual([args.kwargs["timeout"] for args in bounded.await_args_list], [5, 2])
        bridge.request_shutdown.assert_called_once_with()
        bridge.close.assert_awaited_once_with()
        pane.job.close.assert_called_once_with()
        pane.process.sendintr.assert_not_called()
        self.assertIsNone(pane.bridge)
        self.assertEqual(pane.bridge_env, {})

    def test_exact_stop_maps_job_failures_and_bridge_close_timeout(self):
        pane, headers, expected = self.exact_pane()
        path = "/api/control/panes/exact"
        with patch.object(pane.process, "isalive", side_effect=OSError("process unavailable")):
            response = self.client.get(path, headers=headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Cannot verify the pane process")

        for error in (OSError("job unavailable"), RuntimeError("job unavailable")):
            with self.subTest(error=error):
                pane.job.close.side_effect = error
                response = self.client.post(path + "/stop", headers=headers, json=expected)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], "The verified pane session could not be stopped")

        pane.job.close.side_effect = lambda: setattr(pane.process.isalive, "return_value", False)
        pane.bridge = bridge = Mock(close=AsyncMock(side_effect=TimeoutError))
        pane.bridge_env = {"fixture": "bridge"}
        with patch("backend.panes.wait_for_process_exit", side_effect=[False, True]):
            response = self.client.post(path + "/stop", headers=headers, json=expected)
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["detail"], "Pane session stop timed out")
        self.assertIs(pane.bridge, bridge)
        self.assertEqual(pane.bridge_env, {"fixture": "bridge"})
        pane.bridge = None

    def test_exact_stop_rechecks_process_and_generation_after_bridge_wait(self):
        pane, headers, expected = self.exact_pane()
        original_process = pane.process
        for changed in ("process", "session_generation"):
            with self.subTest(changed=changed):
                pane.bridge = bridge = Mock(close=AsyncMock())

                async def replace_session(*_, changed=changed):
                    setattr(pane, changed, Mock())
                    return False

                with (patch.object(pane.session, changed.removeprefix("session_"), getattr(pane, changed)),
                      patch("backend.panes.wait_for_process_exit", side_effect=replace_session)):
                    response = self.client.post("/api/control/panes/exact/stop", headers=headers, json=expected)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["detail"], "Pane session changed during stop")
                self.assertIs(pane.process, original_process)
                pane.job.close.assert_not_called()
                bridge.close.assert_not_awaited()

    def test_pane_action_maps_operational_failure_and_surfaces_coding_errors(self):
        pane, _, _ = self.exact_pane()
        client = TestClient(self.app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 12345),
                            raise_server_exceptions=False)
        with patch.object(self.state, "layout", None):
            for error, status in ((PaneError("pane is still running or stopping"), 409),
                                  (ValueError("coding error"), 500), (RuntimeError("coding error"), 500)):
                with self.subTest(error=error):
                    with (patch.object(pane.session, "process", None),
                          patch.object(startup, "start_pane", side_effect=error)):
                        response = client.post("/api/panes/exact/start", headers=self.auth)
                    self.assertEqual(response.status_code, status)
                    if status == 409:
                        self.assertEqual(
                            response.json()["detail"], "Pane action failed:\n\tpane is still running or stopping",
                        )

    def test_presence_shutdown_still_runs_by_default(self):
        with (patch.dict("os.environ", {"TERMGRID_PROFILE": "ai", "TERMGRID_KEEP_RUNNING_WITHOUT_BROWSER": "0"}),
              patch.object(asyncio, "sleep", new_callable=AsyncMock),
              patch.object(self.state.presence, "expired", return_value=True),
              patch.object(self.state, "shutdown", new_callable=Mock) as shutdown):
            asyncio.run(presence_watch(self.state))
        shutdown.assert_called_once_with()

    def test_opt_in_ai_lifetime_skips_presence_shutdown(self):
        layout = SimpleNamespace(config=SimpleNamespace(keep_running_without_browser=True))
        with (patch.object(self.state, "layout", layout),
              patch.object(self.state, "shutdown", new_callable=Mock) as shutdown):
            asyncio.run(presence_watch(self.state))
        shutdown.assert_not_called()

    def test_presence_ticket_is_single_use(self):
        ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).json()["ticket"]
        with self.client.websocket_connect("ws://127.0.0.1:8791/ws/presence?ticket=" + ticket, headers=self.origin):
            self.assertTrue(self.state.presence.sockets)
        with self.assertRaises(WebSocketDisconnect):  # noqa: SIM117
            with self.client.websocket_connect("ws://127.0.0.1:8791/ws/presence?ticket=" + ticket, headers=self.origin):
                pass

    def test_terminal_ticket_is_single_use(self):
        self.state.panes["test"] = SimpleNamespace(
            connections=PaneConnections(), buffer=deque(), input_gate=asyncio.Lock(),
            status="running", exit_code=None, quota_pause=None,
        )
        self.addCleanup(self.state.panes.pop, "test", None)
        ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": "test"}).json()["ticket"]
        address = "ws://127.0.0.1:8791/ws/term/test?ticket=" + ticket
        with self.client.websocket_connect(address, headers=self.origin) as socket:
            self.assertEqual(socket.receive_json(), {"inputOwner": True})
        with self.assertRaises(WebSocketDisconnect) as denied:
            with self.client.websocket_connect(address, headers=self.origin):
                self.fail("A consumed terminal ticket was accepted")
        self.assertEqual(denied.exception.code, 1008)

    def test_managed_two_windows_transfer_without_pty_writes(self):
        from backend.agent_runtime.host import Host
        from backend.agent_runtime.session import Fake, Session

        pane = SimpleNamespace(
            connections=PaneConnections(), buffer=deque(), input_gate=asyncio.Lock(), write=Mock(),
            status="running", exit_code=None, quota_pause=None, team_stopping=False,
            session_generation="current", definition={"managedAgent": "claude"},
        )
        self.state.panes["test"] = pane
        self.addCleanup(self.state.panes.pop, "test", None)
        host = Host(pane)
        pane.bridge = SimpleNamespace(host=host)
        host.session = Session("current", "claude", Fake())
        host.session.event("ready", "agent")

        def connect():
            ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": "test"}).json()["ticket"]
            return self.client.websocket_connect("ws://127.0.0.1:8791/ws/term/test?ticket=" + ticket, headers=self.origin)

        cmd = {"managed": dict(version=1, generation="current", revision=1, action="send", id="a", text="hello")}
        with connect() as first, connect() as second:
            for ws, owner in ((first, True), (second, False)):
                self.assertEqual(ws.receive_json(), {"inputOwner": owner})
                self.assertEqual(ws.receive_json()["managed"]["state"], "idle")
                self.assertEqual(ws.receive_json(), {"replayEnd": True})
            second.send_json(cmd)
            self.assertEqual(second.receive_json(), {"managedResult": "denied"})
            first.send_bytes(b"raw keystrokes")
            second.send_json({"focus": True})
            self.assertEqual(first.receive_json(), {"inputOwner": False})
            self.assertEqual(second.receive_json(), {"inputOwner": True})
            second.send_json(cmd)
            self.assertEqual(second.receive_json()["managed"]["state"], "working")
            self.assertEqual(first.receive_json()["managed"]["state"], "working")
            self.assertEqual(second.receive_json(), {"managedResult": "queued"})
            followup = {"managed": dict(version=1, generation="current", revision=2,
                                        action="queue", id="b", text="next")}
            first.send_json(followup)
            self.assertEqual(first.receive_json(), {"managedResult": "denied"})
            second.send_json(followup)
            expected = [{"id": "b", "text": "next"}]
            for ws in (first, second):
                self.assertEqual(ws.receive_json()["managed"]["queue"], expected)
            self.assertEqual(second.receive_json(), {"managedResult": "queued"})
        with connect() as observer:
            self.assertEqual(observer.receive_json(), {"inputOwner": True})
            restored = observer.receive_json()["managed"]
            self.assertEqual(restored["command"], "a")
            self.assertEqual(restored["queue"], expected)
        pane.write.assert_not_called()

    def test_focus_transfer_waits_for_prior_input(self):
        entered, release, transferred = threading.Event(), threading.Event(), threading.Event()

        class Pane:
            connections = PaneConnections()
            buffer = deque()
            input_gate = asyncio.Lock()
            status = "running"
            exit_code = None
            quota_pause = None

            def write(self, data):
                entered.set()
                release.wait(3)

        pane = Pane()
        self.state.panes["test"] = pane
        self.addCleanup(self.state.panes.pop, "test", None)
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

    def test_pane_socket_delivers_sanitized_current_pause_and_recovery(self):
        definition = {"id": "quota-test", "title": "Quota test", "role": "agent"}
        source = object()
        reporter = Mock(generation="fixture-generation")
        reporter.send.return_value = "accepted"

        async def register():
            pane = Pane(definition, asyncio.get_running_loop())
            pane.lifecycle.running()
            pane.session_generation = reporter.generation
            self.assertTrue(pane.bind_quota_source(source, "bound-provider", reporter))
            self.assertTrue(pane.observe_quota_hook(source, ClaudeHookEvent(
                "StopFailure", "bound-provider", main_session=True, error="rate_limit", quota_exhausted=True,
            )))
            self.state.panes[definition["id"]] = pane
            return pane

        pane = self.client.portal.call(register)
        self.addCleanup(self.state.panes.pop, definition["id"], None)
        issued = self.client.post("/api/ws-ticket", headers=self.auth, json={"paneId": definition["id"]})
        ticket = issued.json()["ticket"]
        with self.client.websocket_connect(
            "ws://127.0.0.1:8791/ws/term/quota-test?ticket=" + ticket, headers=self.origin,
        ) as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            self.assertEqual(ws.receive_json(), {
                "quotaPause": {"state": "quota_paused", "reason": "quota", "retry_at": None},
            })
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
            self.assertTrue(self.client.portal.call(
                pane.observe_quota_hook, source,
                ClaudeHookEvent("Stop", "bound-provider", main_session=True, successful=True),
            ))
            self.assertEqual(ws.receive_json(), {
                "quotaPause": {"state": "recovered", "reason": None, "retry_at": None},
            })

    def test_reconnect_replays_output_then_reports_prior_exit(self):
        class ExitedPane:
            connections = PaneConnections()
            buffer = deque([b"last output"])
            input_gate = asyncio.Lock()
            status = "exited"
            exit_code = 17
            quota_pause = None

        self.state.panes["test"] = ExitedPane()
        self.addCleanup(self.state.panes.pop, "test", None)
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

        self.enterContext(patch.object(self.state, "layout", None))
        definition = {"id": "test", "title": "Test", "role": "shell", "command": ["test"], "cwd": "."}
        first, first_output = make_process()
        second, second_output = make_process()
        self.addCleanup(second[1].close)
        self.addCleanup(first[1].close)
        self.enterContext(patch("backend.winjob.spawn_gated_pty", side_effect=[first, second]))
        constructor = self.enterContext(patch("backend.panes.ScreenModel"))

        async def register():
            pane = Pane(definition, asyncio.get_running_loop(), spawn=Mock())
            self.state.panes["test"] = pane
            return pane

        pane = self.client.portal.call(register)
        self.addCleanup(self.state.panes.pop, "test", None)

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
        ticket = self.client.post("/api/ws-ticket", headers=self.auth, json={"purpose": "presence"}).json()
        url = "ws://127.0.0.1:8791/ws/presence?ticket=" + ticket["ticket"]
        with self.client.websocket_connect(url, headers=self.origin) as presence:
            start = time.monotonic()
            self.assertEqual(self.client.post("/api/panes/test/restart", headers=self.auth).status_code, 200)
            self.assertGreaterEqual(time.monotonic() - start, 5)
            for seconds in range(5, 0, -1):
                frame = presence.receive_json()
                self.assertEqual(frame["seconds"], seconds)
                self.assertEqual(frame["paneId"], "test")
                self.assertEqual(frame["title"], self.state.panes["test"].definition["title"])
        with connect() as ws:
            self.assertEqual(ws.receive_json(), {"inputOwner": True})
            self.assertEqual(ws.receive_json(), {"replayEnd": True})
            second_output.put("second session")
            self.assertEqual(ws.receive_bytes(), b"second session")
        self.assertIsNone(pane.screen)
        constructor.assert_not_called()


    def test_bootstrap_ignores_corrupt_sidecar(self):
        path = self.directory / "settings.json"
        path.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.client.get("/api/bootstrap").json()["settings"]["version"], 1)
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")
        self.assertFalse(path.with_suffix(".json.bad").exists())

    def test_removing_active_workspace_without_selection_falls_back_to_remaining_workspace(self):
        boot = self.client.get("/api/bootstrap").json()
        settings = boot["settings"]
        original = settings["activeWorkspaceId"]
        settings["workspaces"].append({"id": "second", "name": "Second", "layout": {}, "maximized": None})
        settings["activeWorkspaceId"] = "second"
        selected = self.client.put("/api/settings", headers=self.auth, json={
            "settings": settings, "revision": boot["revision"],
        })
        self.assertEqual(selected.status_code, 200, selected.text)
        selected_state = selected.json()
        self.assertEqual(selected_state["settings"]["activeWorkspaceId"], "second")

        settings = selected_state["settings"]
        settings["workspaces"] = [workspace for workspace in settings["workspaces"] if workspace["id"] == original]
        del settings["activeWorkspaceId"]
        removed = self.client.put("/api/settings", headers=self.auth, json={
            "settings": settings, "revision": selected_state["revision"],
        })
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()["settings"]["activeWorkspaceId"], original)

    def test_workspace_edits_preserve_selection_in_session_and_reload_authored_layout(self):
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
        self.assertNotIn('"activeWorkspace"', (self.directory / "test.jsonc").read_text(encoding="utf-8"))
        settings["workspaces"].reverse()
        reordered = self.client.put("/api/settings", headers=self.auth, json={
            "settings": settings, "revision": added.json()["revision"],
        })
        self.assertEqual(reordered.status_code, 200, reordered.text)
        self.assertEqual(reordered.json()["settings"]["activeWorkspaceId"], original)

        reordered_state = reordered.json()
        self.assertEqual(
            [space["id"] for space in reordered_state["settings"]["workspaces"]], ["second", original],
        )
        selected = self.client.put("/api/settings", headers=self.auth, json={
            "settings": reordered_state["settings"] | {"activeWorkspaceId": "second"},
            "revision": reordered_state["revision"],
        })
        self.assertEqual(selected.status_code, 200, selected.text)
        self.assertEqual(selected.json()["settings"]["activeWorkspaceId"], "second")

        self.client.__exit__(None, None, None)
        with TestClient(self.app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 12345)) as relaunched:
            restored = relaunched.get("/api/bootstrap").json()
            self.assertEqual(restored["settings"]["activeWorkspaceId"], original)
            self.assertEqual([space["id"] for space in restored["settings"]["workspaces"]], [original])
