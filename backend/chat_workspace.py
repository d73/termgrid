"""Locate the configured aiChat room without starting or controlling it."""

import asyncio
import json

import h11

from backend.service_readiness import REQUEST_TIMEOUT, read_ready_json


def room_origin(runtime, own_port):
    if runtime is None or not any(space.get("type") == "aiChat" for space in runtime.config.workspaces):
        return None
    catalog = runtime.config.catalog
    directory = catalog.bindings.values.get("CHATROOM_DIR")
    root = runtime.root / directory if directory else runtime.root.parent / "aiChat"
    try:
        with (root / "data" / "web-port-runtime.json").open("rb") as stream:
            raw = stream.read(4097)
            if len(raw) > 4096:
                return None
            record = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(record, dict):
        return None
    port = record.get("port")
    if type(port) is not int or not 1024 <= port <= 65535 or port == own_port:
        return None
    # Never accept an arbitrary URL, hostname, path or token from the file.
    return f"http://127.0.0.1:{port}"


async def room_ready(origin):
    if not origin:
        return False
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            error = await read_ready_json(f"{origin}/api/ready", {"service": "dchatroom", "ready": True})
            return error is None
    except (OSError, ValueError, RecursionError, h11.ProtocolError):
        return False
