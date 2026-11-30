"""Validate and retain local browser performance events."""

import asyncio
import json
import re
import sys
import time
import tomllib
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException
from starlette.requests import ClientDisconnect

BODY_LIMIT = 1024
LOG_LIMIT = 256 * 1024
MAX_PENDING_WRITES = 8
LOG_NAME = "diagnostics.jsonl"
FIELDS = {"event", "timestamp", "pageId", "paneCount"}
EVENT_FIELDS = {
    "renderer_startup": set(),
    "renderer_selected": {"renderer"},
    "webgl_context_lost": set(),
    "renderer_fallback": {"renderer"},
    "long_task": {"durationMs"},
}
UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
PAGE_ID = re.compile(r"[0-9a-f]{16}")


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def bounded_integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def decode_event(body):
    record = json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(record, dict):
        raise ValueError("expected an object")
    event = record.get("event")
    if not isinstance(event, str) or event not in EVENT_FIELDS or record.keys() != FIELDS | EVENT_FIELDS[event]:
        raise ValueError("invalid event or fields")
    timestamp, page_id = record["timestamp"], record["pageId"]
    if not isinstance(timestamp, str) or not UTC_TIMESTAMP.fullmatch(timestamp):
        raise ValueError("invalid timestamp")
    datetime.fromisoformat(timestamp)
    if not isinstance(page_id, str) or not PAGE_ID.fullmatch(page_id):
        raise ValueError("invalid page ID")
    if not bounded_integer(record["paneCount"], 0, 32):
        raise ValueError("invalid pane count")
    if event == "renderer_selected" and record["renderer"] not in ("webgl", "dom"):
        raise ValueError("invalid renderer")
    if event == "renderer_fallback" and record["renderer"] != "dom":
        raise ValueError("invalid fallback renderer")
    if event == "long_task" and not bounded_integer(record["durationMs"], 50, 3_600_000):
        raise ValueError("invalid task duration")
    return record


@lru_cache(maxsize=1)
def build_version(root):
    try:
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root is not None:
            version = (Path(bundle_root) / "termgrid-version.txt").read_text(encoding="utf-8").strip()
        else:
            with (root / "tooling" / "python" / "pyproject.toml").open("rb") as source:
                project = tomllib.load(source).get("project")
            version = project.get("version") if isinstance(project, dict) else None
    except (OSError, ValueError):
        return None
    if isinstance(version, str) and re.fullmatch(r"[0-9][0-9A-Za-z.+!-]{0,63}", version):
        return version
    return None


def append_record(directory, root, record):
    build = build_version(root)
    if build is not None:
        record["build"] = build
    line = json.dumps(record, separators=(",", ":")).encode("utf-8") + b"\n"
    path = directory / LOG_NAME
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        size = 0
    if size + len(line) > LOG_LIMIT:
        path.replace(directory / (LOG_NAME + ".1"))
    with path.open("ab") as stream:
        stream.write(line)


class Diagnostics:
    def __init__(self):
        self.buckets = {}
        self.pending = 0
        self.write_lock = asyncio.Lock()

    def accept(self, event):
        burst, refill = (4, 6) if event == "long_task" else (64, 12)
        now = time.monotonic()
        balance, previous = self.buckets.get(event, (burst, now))
        balance = min(burst, balance + (now - previous) * refill / 60)
        if balance < 1:
            return False
        self.buckets[event] = (balance - 1, now)
        return True

    async def save(self, directory, root, record):
        try:
            async with self.write_lock:
                await asyncio.to_thread(append_record, directory, root, record)
        except OSError:
            return False
        finally:
            self.pending -= 1
        return True

    async def report(self, request, directory, root):
        media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type != "application/json":
            raise HTTPException(415, "Diagnostics require application/json")
        body = bytearray()
        try:
            async for chunk in request.stream():
                if len(body) + len(chunk) > BODY_LIMIT:
                    raise HTTPException(413, "Diagnostics body is too large")
                body.extend(chunk)
            record = decode_event(body)
        except (ClientDisconnect, ValueError, RecursionError):
            raise HTTPException(400, "Invalid diagnostics event") from None
        if not self.accept(record["event"]):
            raise HTTPException(429, "Diagnostics rate limit reached")
        if self.pending >= MAX_PENDING_WRITES:
            raise HTTPException(503, "Diagnostics storage is busy")
        record["receivedAt"] = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        self.pending += 1
        worker = asyncio.create_task(self.save(directory, root, record))
        # A disconnected client cannot free the write slot while its write is still pending.
        if not await asyncio.shield(worker):
            raise HTTPException(503, "Diagnostics storage is unavailable")
        return {"ok": True}
