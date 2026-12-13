"""Per-pane authenticated, length-framed injection bridge on loopback."""

import asyncio
import contextlib
import hmac
import json
import secrets
import struct
from collections import OrderedDict

MAX_FRAME = 1024 * 1024
# The delivery client retries the same ID for up to 60 seconds.
REQUEST_RETENTION = 65
MAX_REQUESTS = 4096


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
                    now = asyncio.get_running_loop().time
                    while self.requests and next(iter(self.requests.values()))[0] <= now():
                        self.requests.popitem(last=False)
                    if request_id not in self.requests:
                        if len(self.requests) >= MAX_REQUESTS:
                            return
                        # The lock serializes duplicate attempts before any PTY write.
                        # Keep uncertain outcomes so a reconnect cannot replay a paste.
                        self.requests[request_id] = (float("inf"), False)
                        accepted = False
                        try:
                            await asyncio.to_thread(self.pane.inject, text)
                            accepted = True
                        finally:
                            self.requests[request_id] = (now() + REQUEST_RETENTION, accepted)
                    if not self.requests[request_id][1]:
                        return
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
