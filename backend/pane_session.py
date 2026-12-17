"""Resources scoped to one terminal launch, including its bounded replay history."""

import threading
from collections import deque
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from typing import Protocol

from backend.screen_model import ScreenModel


class TerminalProcess(Protocol):
    """Operations shared by the local PTY and elevated helper."""

    def isalive(self) -> bool: ...
    def sendintr(self) -> None: ...
    def wait(self) -> int | None: ...
    def read(self, size: int, /) -> str: ...
    def write(self, text: str, /) -> int | None: ...
    def setwinsize(self, rows: int, cols: int, /) -> None: ...
    def close(self, force: bool = False) -> None: ...


class Closeable(Protocol):
    def close(self) -> None: ...


def close_terminal_process(process):
    """Release a PTY even if pywinpty already marked it closed in isalive()."""
    with suppress(OSError, EOFError, RuntimeError):
        process.close(force=True)
    # pywinpty 3.1 can leave both reader sockets open after process exit.
    for name in ("fileobj", "_server"):
        stream = getattr(process, name, None)
        if stream is not None:
            with suppress(OSError, EOFError, RuntimeError, ValueError):
                stream.close()


class TerminalBuffer:
    def __init__(self, limit=2 * 1024 * 1024):
        self.limit = limit
        self._chunks = deque()
        self._size = 0

    def __iter__(self):
        return iter(self._chunks)

    def __len__(self):
        return len(self._chunks)

    def append(self, data):
        data = data[-self.limit:]
        self._chunks.append(data)
        self._size += len(data)
        while self._size > self.limit:
            self._size -= len(self._chunks.popleft())
        return data


@dataclass
class PaneSession:
    process: TerminalProcess | None = None
    job: Closeable | None = None
    gate: Closeable | None = None
    generation: str | None = None
    screen: ScreenModel | None = None
    buffer: TerminalBuffer = field(default_factory=TerminalBuffer, init=False)
    reader: threading.Thread | None = field(default=None, init=False)
    monitor: threading.Thread | None = field(default=None, init=False)

    def _resources(self):
        if self.process is None or self.job is None or self.gate is None:
            raise RuntimeError("A running pane requires a process, job and launch gate")
        return self.process, self.job, self.gate

    def start(self, loop, publish, exited, diagnostics, parser):
        self._resources()
        self.reader = threading.Thread(target=self.read, args=(loop, publish, exited, diagnostics, parser), daemon=True)
        self.monitor = threading.Thread(target=self._monitor, daemon=True)
        self.reader.start()
        self.monitor.start()

    def interrupt(self, grace):
        if self.process is None:
            return
        with suppress(OSError, EOFError):
            self.process.sendintr()
        timer = threading.Timer(grace, self._terminate)
        timer.daemon = True
        timer.start()

    def _terminate(self):
        if self.job:
            with suppress(OSError, EOFError):
                self.job.close()

    def _monitor(self):
        process, job, _ = self._resources()
        try:
            process.wait()
        finally:
            # A pane may leave descendants alive after its main command exits.
            job.close()

    def read(self, loop, publish, exited, diagnostics=None, session=None):
        process, job, gate = self._resources()
        screen = self.screen
        try:
            while True:
                text = process.read(4096)
                if not text:
                    continue
                data = text.encode("utf-8", errors="replace")
                # pyte parses on the pane reader thread, not the asyncio loop.
                if screen is not None:
                    if session is None:
                        screen.feed(data)
                    else:
                        session.feed(screen, data)
                loop.call_soon_threadsafe(publish, data, process)
        except (EOFError, OSError, RuntimeError):
            pass
        finally:
            # Unwind in reverse order, even when an earlier cleanup fails.
            with ExitStack() as cleanup:
                cleanup.callback(self._notify_exit, loop, exited)
                cleanup.callback(close_terminal_process, process)
                cleanup.callback(gate.close)
                cleanup.callback(job.close)
                if session is not None and diagnostics is not None:
                    diagnostics.finish_session(session)

    def _notify_exit(self, loop, exited):
        with suppress(RuntimeError):  # Event loop already closed during shutdown.
            loop.call_soon_threadsafe(exited, self.process)
