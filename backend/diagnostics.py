"""Retain local browser performance events and optional server parser timings."""

import asyncio
import contextlib
import json
import re
import sys
import time
import tomllib
from collections import deque
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from starlette.requests import ClientDisconnect

from backend.paths import DIAGNOSTICS_LOG, PARSER_DIAGNOSTICS_LOG

BODY_LIMIT = 1024
LOG_LIMIT = 256 * 1024
MAX_PENDING_WRITES = 8
LOG_NAME = DIAGNOSTICS_LOG
PARSER_LOG_NAME = PARSER_DIAGNOSTICS_LOG
PARSER_DIAGNOSTICS_ENV = "TERMGRID_SCREEN_PARSER_DIAGNOSTICS"
PARSER_INTERVAL = 30
# Allow old and replacement readers to overlap during a restart.
MAX_PARSER_SESSIONS = 64
SERVER_EVENT_FIELDS = {
    "screen_parser": {
        "paneId", "sessionGeneration", "calls", "bytes", "cpuNs", "wallNs", "intervalNs", "final",
    },
}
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


def append_record(directory, root, record, *, name=LOG_NAME):
    build = build_version(root)
    if build is not None:
        record["build"] = build
    line = json.dumps(record, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(line) > BODY_LIMIT:
        return
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        size = 0
    if size + len(line) > LOG_LIMIT:
        path.replace(directory / (name + ".1"))
    with path.open("ab") as stream:
        stream.write(line)


class ParserSession:
    def __init__(self, pane_id, generation):
        self.pane_id = pane_id
        self.generation = generation
        self.lock = Lock()
        self.started = time.monotonic_ns()
        self.calls = self.bytes = self.cpu_ns = self.wall_ns = 0

    def feed(self, screen, data):
        wall_start = time.perf_counter_ns()
        cpu_start = time.thread_time_ns()
        try:
            screen.feed(data)
        finally:
            cpu = time.thread_time_ns() - cpu_start
            wall = time.perf_counter_ns() - wall_start
            with self.lock:
                self.calls += 1
                self.bytes += len(data)
                self.cpu_ns += cpu
                self.wall_ns += wall

    def summary(self, *, final):
        with self.lock:
            now = time.monotonic_ns()
            record = {
                "event": "screen_parser",
                "paneId": self.pane_id,
                "sessionGeneration": self.generation,
                "calls": self.calls,
                "bytes": self.bytes,
                "cpuNs": self.cpu_ns,
                "wallNs": self.wall_ns,
                "intervalNs": now - self.started,
                "final": final,
            }
            self.started = now
            self.calls = self.bytes = self.cpu_ns = self.wall_ns = 0
            return record


class ParserDiagnostics:
    """A bounded per-profile collector with one asynchronous batch writer."""

    def __init__(self, directory, root, loop):
        self.directory, self.root, self.loop = directory, root, loop
        self.lock = Lock()
        self.sessions = set()
        self.finished = deque(maxlen=MAX_PARSER_SESSIONS)
        self.wake = asyncio.Event()
        self.closed = False

    def start_session(self, pane_id, generation):
        with self.lock:
            if self.closed or len(self.sessions) >= MAX_PARSER_SESSIONS:
                return None
            session = ParserSession(pane_id, generation)
            self.sessions.add(session)
            return session

    def finish_session(self, session):
        with self.lock:
            if session not in self.sessions:
                return
            self.sessions.remove(session)
            wake = not self.finished
            self.finished.append(session.summary(final=True))
            if wake:
                with contextlib.suppress(RuntimeError):
                    self.loop.call_soon_threadsafe(self.wake.set)

    def _drain(self, *, periodic):
        with self.lock:
            self.wake.clear()
            records = list(self.finished)
            self.finished.clear()
            if periodic or self.closed:
                records.extend(session.summary(final=self.closed) for session in self.sessions)
            if self.closed:
                self.sessions.clear()
            return records, self.closed

    def _write(self, records):
        for record in records:
            if record.keys() != {"event"} | SERVER_EVENT_FIELDS[record["event"]]:
                continue
            try:
                append_record(self.directory, self.root, record, name=PARSER_LOG_NAME)
            except OSError:
                return  # Drop the unwritable batch and retry at the next flush.

    async def run(self):
        deadline = self.loop.time() + PARSER_INTERVAL
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), max(0, deadline - self.loop.time()))
            periodic = self.loop.time() >= deadline
            if periodic:
                deadline = self.loop.time() + PARSER_INTERVAL
            records, closed = self._drain(periodic=periodic)
            if records:
                await asyncio.to_thread(self._write, records)
            if closed:
                return

    def close(self):
        with self.lock:
            self.closed = True
            self.wake.set()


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
