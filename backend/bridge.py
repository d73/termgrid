"""Per-pane authenticated, length-framed injection bridge on loopback."""

import asyncio
import contextlib
import hmac
import json
import secrets
import struct
from collections import OrderedDict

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
        self.token = secrets.token_urlsafe(32)
        self.server = None
        self.clients = set()
        self.lock = asyncio.Lock()
        self.accepted = OrderedDict()
        self.shutdown = asyncio.Event()
        self.startup_finished = asyncio.Event()

    async def start(self):
        self.server = await asyncio.start_server(self._handle, host="127.0.0.1", port=0)
        port = self.server.sockets[0].getsockname()[1]
        return {"TERMGRID_BRIDGE_PORT": str(port), "TERMGRID_BRIDGE_TOKEN": self.token}

    async def _handle(self, reader, writer):
        self.clients.add(writer)
        try:
            peer = writer.get_extra_info("peername")
            if not peer or peer[0] != "127.0.0.1":
                return
            hello = await asyncio.wait_for(read_frame(reader), 5)
            token = hello.get("token")
            if hello.get("type") != "hello" or not isinstance(token, str) or not hmac.compare_digest(token, self.token):
                return
            await write_frame(writer, {"type": "ready"})
            self.startup_finished.set()
            while True:
                message = await read_frame(reader)
                if message.get("type") == "wait_shutdown":
                    await self.shutdown.wait()
                    await write_frame(writer, {"type": "shutdown"})
                    return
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
                    if request_id not in self.accepted:
                        await asyncio.to_thread(self.pane.inject, text)
                        self.accepted[request_id] = None
                        if len(self.accepted) > 4096:
                            self.accepted.popitem(last=False)
                    await write_frame(writer, {"type": "accepted", "id": request_id})
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ValueError, RuntimeError, TimeoutError):
            pass
        finally:
            self.clients.discard(writer)
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def close(self):
        self.shutdown.set()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        for client in tuple(self.clients):
            client.close()

    def request_shutdown(self):
        self.shutdown.set()
