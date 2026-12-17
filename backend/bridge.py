"""Per-pane authenticated, length-framed injection bridge on loopback."""

import asyncio
import contextlib
import json
import logging
import secrets
import struct
from collections import OrderedDict

from backend.agent_runtime.host import Host
from backend.core import token_matches

MAX_FRAME = 1024 * 1024
# The delivery client retries the same ID for up to 60 seconds.
REQUEST_RETENTION = 65
MAX_REQUESTS = 4096

log = logging.getLogger(__name__)
_PANE_FAILURES = {
    "interactive input cancelled the injection": ("interactive", "interactive_cancel"),
    "pane write was incomplete": ("write", "write_incomplete"),
    "pane stopped during injection": ("session", "session_changed"),
}
_SAFE_EXCEPTION_TYPES = (RuntimeError, ValueError, TypeError, TimeoutError, OSError, ConnectionError, BrokenPipeError)


def _injection_failure(exc):
    kind = type(exc)
    stage, reason = ("injection", "unknown")
    if kind is RuntimeError and len(exc.args) == 1 and type(exc.args[0]) is str:
        stage, reason = _PANE_FAILURES.get(exc.args[0], (stage, reason))
    return {
        "stage": stage,
        "reason": reason,
        "exception_type": kind.__name__ if kind in _SAFE_EXCEPTION_TYPES else "Exception",
    }


async def read_frame(reader):
    length = struct.unpack("!I", await reader.readexactly(4))[0]
    if length > MAX_FRAME:
        raise ValueError("oversized frame")
    value = json.loads(await reader.readexactly(length))
    if not isinstance(value, dict):
        raise ValueError("frame must be an object")
    return value


async def write_frame(writer, value):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_FRAME:
        raise ValueError("oversized frame")
    writer.write(struct.pack("!I", len(data)) + data)
    await writer.drain()


class PaneBridge:
    def __init__(self, pane):
        self.pane = pane
        self.host = Host(pane) if getattr(pane, "definition", {}).get("managedAgent") else None
        self.managed_writer = None
        self.token = secrets.token_urlsafe(32)
        self.server = None
        self.clients = set()
        self.lock = asyncio.Lock()
        self.requests = OrderedDict()
        self.shutdown = asyncio.Event()
        self.startup_finished = asyncio.Event()

    async def start(self):
        self.server = await asyncio.start_server(self._handle, host="127.0.0.1", port=0)
        port = self.server.sockets[0].getsockname()[1]
        return {"TERMGRID_BRIDGE_PORT": str(port), "TERMGRID_BRIDGE_TOKEN": self.token}

    async def _handle(self, reader, writer):
        self.clients.add(writer)
        try:
            if self.server is None or not self.server.is_serving():
                return
            peer = writer.get_extra_info("peername")
            if not peer or peer[0] != "127.0.0.1":
                return
            hello = await asyncio.wait_for(read_frame(reader), 5)
            token = hello.get("token")
            if hello.get("type") != "hello" or not isinstance(token, str) or not token_matches(token, self.token):
                return
            await write_frame(writer, {"type": "ready"})
            self.startup_finished.set()
            while True:
                message = await read_frame(reader)
                if message.get("type") == "wait_shutdown":
                    await self.shutdown.wait()
                    await write_frame(writer, {"type": "shutdown"})
                    return
                if self.host:
                    if message.get("version") != 1 or self.shutdown.is_set():
                        return
                    kind = message.get("type")
                    if kind == "managed_start":
                        async with self.pane.input_gate:
                            self.host.start(message.get("proxy", ""), message.get("identity"))
                            self.managed_writer = writer
                    elif writer is not self.managed_writer or kind not in ("managed_snapshot", "managed_send", "managed_answer"):
                        return
                    outcome = "ok"
                    if kind == "managed_send":
                        outcome = self.host.command(message, worker=True)
                    elif kind == "managed_answer":
                        outcome = self.host.command({**message, "action": "answer"})
                    snapshot = self.host.wrapper_snapshot()
                    await write_frame(writer, {"type": "managed", "result": outcome, **snapshot})
                    continue
                if message.get("type") == "screen":
                    screen = self.pane.screen
                    snapshot = {"type": "screen", "valid": False, "rows": []}
                    if screen is not None:
                        snapshot = await asyncio.to_thread(screen.snapshot)
                    await write_frame(writer, snapshot)
                    continue
                request_id, text = message.get("id"), message.get("text")
                if (
                    message.get("type") != "inject"
                    or not isinstance(request_id, str)
                    or len(request_id) != 32
                    or not isinstance(text, str)
                    or len(text.encode("utf-8")) > MAX_FRAME // 2
                ):
                    return
                async with self.lock:
                    now = asyncio.get_running_loop().time
                    while self.requests and next(iter(self.requests.values()))[0] <= now():
                        self.requests.popitem(last=False)
                    if request_id not in self.requests:
                        if len(self.requests) >= MAX_REQUESTS:
                            return
                        # The lock serializes duplicate attempts before any PTY write.
                        # Keep uncertain outcomes so a reconnect cannot replay a paste.
                        failure = {"stage": "injection", "reason": "unknown", "exception_type": "Exception"}
                        self.requests[request_id] = (float("inf"), failure)
                        try:
                            await asyncio.to_thread(self.pane.inject, text)
                            failure = None
                        except Exception as exc:
                            failure = _injection_failure(exc)
                            log.warning("PTY prompt delivery unconfirmed (stage=%s, reason=%s, exception=%s)",
                                        failure["stage"], failure["reason"], failure["exception_type"])
                        finally:
                            self.requests[request_id] = (now() + REQUEST_RETENTION, failure)
                    failure = self.requests[request_id][1]
                    if failure is not None:
                        # Legacy clients still receive EOF on an uncertain outcome.
                        if message.get("failure_details") is True:
                            await write_frame(writer, {"type": "unconfirmed", "id": request_id, **failure})
                        return
                    await write_frame(writer, {"type": "accepted", "id": request_id})
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ValueError, RuntimeError, TimeoutError):
            pass
        finally:
            if self.host and self.managed_writer is writer:
                self.host.stopping = True
            self.clients.discard(writer)
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def close(self):
        self.shutdown.set()
        if self.server:
            self.server.close()
        # wait_closed can wait for existing clients, including idle handshakes.
        for client in tuple(self.clients):
            client.close()
        if self.server:
            await self.server.wait_closed()
        if self.host:
            await self.host.close()

    def request_shutdown(self):
        self.shutdown.set()
        if self.host:
            self.host.stopping = True
