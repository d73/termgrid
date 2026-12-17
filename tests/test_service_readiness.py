import asyncio
import json
import socket
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend.api import startup
from backend.api.pane_routes import pane_action
from backend.api.startup import start_automatic
from backend.app_state import AppState
from backend.panes import Pane
from backend.service_readiness import MAX_RESPONSE_BYTES, read_ready_json, wait_for_service

READY = {"service": "agentchattr", "ready": True}


def readiness(url, *, timeout=0.15):
    return {
        "name": "agentchattr",
        "check": {"type": "httpJson", "url": url, "expect": READY},
        "timeoutSeconds": timeout,
        "intervalSeconds": 0.01,
    }


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.request_count = 0
        self.status = 200
        self.payload = READY
        self.hang = False
        self.first_request = asyncio.Event()
        self.server = await asyncio.start_server(self.respond, "127.0.0.1", 0)
        self.addAsyncCleanup(self.server.wait_closed)
        self.addCleanup(self.server.close)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/api/ready"

    async def respond(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            self.assertTrue(request.startswith(b"GET /api/ready HTTP/1.1\r\n"))
            self.request_count += 1
            self.first_request.set()
            if self.hang:
                await reader.read()
                return
            body = json.dumps(self.payload).encode()
            writer.write(f"HTTP/1.1 {self.status} Test\r\nContent-Length: {len(body)}\r\n".encode()
                         + b"Location: /other\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_ready_on_the_configured_port(self):
        self.payload = READY | {"extra": "ignored"}
        self.assertIsNone(await wait_for_service(readiness(self.url)))
        self.assertEqual(self.request_count, 1)

    async def test_retries_until_mcp_becomes_ready(self):
        self.status = 503
        check = asyncio.create_task(wait_for_service(readiness(self.url, timeout=2)))
        try:
            await asyncio.wait_for(self.first_request.wait(), 1)
            self.assertFalse(check.done())
            self.status = 200
            self.assertIsNone(await check)
        finally:
            check.cancel()
            await asyncio.gather(check, return_exceptions=True)
        self.assertGreaterEqual(self.request_count, 2)

    async def test_web_up_with_mcp_down_times_out(self):
        self.status = 503
        error = await wait_for_service(readiness(self.url))
        self.assertIn("HTTP 503", error)
        self.assertIn("Start agentchattr and retry", error)

    async def test_missing_listener_times_out(self):
        with socket.socket() as unopened:
            unopened.bind(("127.0.0.1", 0))
            port = unopened.getsockname()[1]
            error = await wait_for_service(readiness(f"http://127.0.0.1:{port}/api/ready"))
        self.assertIn("did not become ready", error)

    async def test_wrong_service_and_wrong_json_type_are_rejected(self):
        for payload in (READY | {"service": "other"}, READY | {"ready": 1}):
            with self.subTest(payload=payload):
                self.payload = payload
                self.assertIn("expected readiness fields", await read_ready_json(self.url, READY))

    async def test_redirect_is_not_followed(self):
        self.status = 302
        self.assertEqual(await read_ready_json(self.url, READY), "HTTP 302")
        self.assertEqual(self.request_count, 1)

    async def test_response_body_is_bounded(self):
        self.payload = READY | {"extra": "a" * MAX_RESPONSE_BYTES}
        self.assertIn("size limit", await read_ready_json(self.url, READY))

    async def test_stalled_response_respects_the_deadline(self):
        self.hang = True
        error = await asyncio.wait_for(wait_for_service(readiness(self.url)), 1)
        self.assertIn("request timed out", error)

    async def test_non_loopback_is_rejected_before_connecting(self):
        with (patch("backend.service_readiness.asyncio.open_connection", new_callable=AsyncMock) as connect,
              self.assertRaisesRegex(ValueError, "loopback")):
            await read_ready_json("http://192.0.2.1/api/ready", READY)
        connect.assert_not_awaited()


class StartupReadinessTests(unittest.IsolatedAsyncioTestCase):
    def pane(self, pane_id, **definition):
        return Pane(
            {"id": pane_id, "title": pane_id, "role": "custom", "autoStart": True, **definition},
            asyncio.get_running_loop(),
        )

    async def test_consoles_start_while_one_shared_check_gates_wrappers_in_order(self):
        requirement = readiness("http://127.0.0.1:8300/api/ready")
        primary = self.pane("primary", requiresServices=[requirement])
        follower = self.pane("follower", requiresServices=[requirement], readyAfter=["primary"])
        console = self.pane("console")
        console_started = asyncio.Event()
        ready = asyncio.Event()
        started = []

        async def start(pane):
            started.append(pane.definition["id"])
            if pane is console:
                console_started.set()

        async def wait_until_ready(item):
            await ready.wait()

        with (patch.object(startup, "wait_for_service", side_effect=wait_until_ready) as probe,
              patch.object(startup, "start_pane", side_effect=start),
              patch.object(asyncio, "sleep", new_callable=AsyncMock)):
            task = asyncio.create_task(start_automatic([follower, primary, console]))
            try:
                await asyncio.wait_for(console_started.wait(), 1)
                self.assertEqual(started, ["console"])
                ready.set()
                await asyncio.wait_for(task, 1)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        probe.assert_awaited_once_with(requirement)
        self.assertEqual(started, ["console", "primary", "follower"])

    async def test_failed_startup_and_manual_start_allow_fresh_retry(self):
        requirement = readiness("http://127.0.0.1:8300/api/ready")
        wrapper = self.pane("wrapper", requiresServices=[requirement])
        error = "Service agentchattr did not become ready. Start agentchattr and retry."

        async def start(pane):
            pane.lifecycle.running()

        state = AppState(panes={"wrapper": wrapper})
        with (patch.object(startup, "wait_for_service", side_effect=[error, error, None]) as probe,
              patch.object(startup, "start_pane", side_effect=start) as spawn):
            await start_automatic([wrapper])
            self.assertEqual(wrapper.status, "failed")
            self.assertIn(error, wrapper.start_error)
            with self.assertRaises(HTTPException) as failed_start:
                await pane_action(state, "wrapper", "start")
            self.assertEqual(failed_start.exception.status_code, 409)
            self.assertIn(error, wrapper.start_error)
            spawn.assert_not_awaited()
            await pane_action(state, "wrapper", "start")
        self.assertEqual(probe.await_count, 3)
        spawn.assert_awaited_once_with(wrapper)
        self.assertEqual(wrapper.status, "running")
        self.assertIsNone(wrapper.start_error)
