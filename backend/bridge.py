"""Per-pane authenticated, length-framed managed agent bridge on loopback."""

import asyncio
import contextlib
import json
import secrets
import struct

from backend.agent_runtime.host import Host
from backend.core import token_matches

MAX_FRAME = 1024 * 1024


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
                if not self.host:
                    return
                if message.get("version") != 1 or self.shutdown.is_set():
                    return
                kind = message.get("type")
                if kind == "managed_start":
                    async with self.pane.input_gate:
                        self.host.start(message.get("proxy", ""), message.get("identity"))
                        self.managed_writer = writer
                elif writer is not self.managed_writer or kind not in (
                    "managed_snapshot", "managed_send", "managed_answer"
                ):
                    return
                outcome = "ok"
                if kind == "managed_send":
                    outcome = self.host.command(message, worker=True)
                elif kind == "managed_answer":
                    outcome = self.host.command({**message, "action": "answer"})
                snapshot = self.host.wrapper_snapshot()
                await write_frame(writer, {"type": "managed", "result": outcome, **snapshot})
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
