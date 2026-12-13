"""ConPTY pane lifecycle. Output stays in memory and is bounded per pane."""

import asyncio
import contextlib
import os
import re
import secrets
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from backend.diagnostics import PARSER_DIAGNOSTICS_ENV
from backend.quota_pause import PAUSED, PaneQuotaSession
from backend.screen_model import ScreenModel

DEFAULT_INJECTION_BASE = 2
CODEX_COMPOSER_TIMEOUT = 18
CODEX_PASTE_TIMEOUT = 23
CODEX_FRAME_INTERVAL = .06
CODEX_FRAME_STABILITY = .22

CURSOR_QUERY = "\x1b[6n"
CURSOR_REPLY = re.compile(r"\x1b\[\d+;\d+R")
TERMINAL_REPLIES = re.compile(r"(?:\x1b\[(?:\d+;\d+R|[?>][\d;]+c))+")
COLLAPSED_PASTE = re.compile(r"\[Pasted[ \n]+Content[ \n]+([0-9,\n]{1,12})[ \n]+chars[ \n]*\]")
SETUP_DIALOG = re.compile(r"folder access|trust this folder|set up the codex|esc back|agent command center", re.IGNORECASE)

SESSION_ENV = {"TERMGRID_INSTANCE_ID", "TERMGRID_PANE_ID", "TERMGRID_SESSION_GENERATION"}


class PaneError(RuntimeError):
    """An expected failure while operating a pane."""


class PaneNotFound(PaneError):
    """The requested pane is absent or no longer registered."""


class PaneProcessError(PaneError):
    """The process adapter could not confirm whether a session is alive."""


class PaneShutdownTimeout(PaneError):
    """A verified stop could not finish within its time budget."""


def process_running(process):
    try:
        return process is not None and process.isalive()
    except (OSError, RuntimeError) as exc:
        raise PaneProcessError(str(exc)) from exc


async def wait_for_process_exit(process, timeout):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while process_running(process):
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(remaining, 0.1))
    return True


def injection_delay(base, characters):
    """Allow more paste-processing time for longer prompts, with a bounded wait."""
    return base + min(8, characters / 1000)


def launches_codex(command):
    if not command:
        return False
    executable = Path(command[0]).stem.lower()
    if executable == "codex":
        return True
    return (
        executable in {"python", "pythonw"}
        and len(command) >= 3
        and Path(command[1]).name.lower() == "wrapper.py"
        and command[2] == "codex"
    )


class CodexComposer:
    """Readiness evidence for a single PTY session."""

    # The current Codex composer shows this generic placeholder when empty.
    EMPTY_ROWS = frozenset({("",), ("Ask Codex to do anything",)})
    INPUT_COLUMN = 2

    def __init__(self, screen):
        self.screen = screen
        self.query_tail = ""
        self.cursor_requested = False
        self.cursor_answered = False
        self.input_revision = 0

    def observe_output(self, text):
        combined = self.query_tail + text
        self.cursor_requested |= CURSOR_QUERY in combined
        self.query_tail = combined[-(len(CURSOR_QUERY) - 1):]

    def observe_write(self, text):
        if TERMINAL_REPLIES.fullmatch(text):
            if self.cursor_requested and CURSOR_REPLY.search(text):
                self.cursor_answered = True
        else:
            self.input_revision += 1

    @staticmethod
    def _shaded_bounds(display, rows, cursor_y, columns):
        # Codex can replace both rules with full-width tinted padding after
        # startup. Follow the gutter so highlighted paste text can vary in color.
        buffer = getattr(display, "buffer", None)
        if buffer is None or not 0 < cursor_y < len(rows) - 1:
            return None
        shade = buffer[cursor_y][0].bg
        if shade == "default":
            return None
        start = end = cursor_y
        while start > 0 and buffer[start - 1][0].bg == shade:
            start -= 1
        while end + 1 < len(rows) and buffer[end + 1][0].bg == shade:
            end += 1
        # A shaded gutter alone also appears in other Codex widgets. Require
        # empty padding rows that carry the shade across the full viewport.
        if not start < cursor_y < end or rows[start] or rows[end]:
            return None
        if any(buffer[y][x].bg != shade for y in (start, end) for x in range(columns)):
            return None
        return start, end

    def frame(self):
        # Read text, cursor and per-cell backgrounds from the same display.
        with self.screen.lock:
            if not self.screen.valid:
                return None
            display = self.screen.screen.current
            raw_rows = display.display
            cursor_x, cursor_y = display.cursor.x, display.cursor.y
            columns = self.screen.cols
            rows = [row.rstrip(" ") for row in raw_rows]
            dividers = [index for index, row in enumerate(rows) if len(row) >= 2 and set(row) == {"─"}]
            has_rules = len(dividers) >= 2 and dividers[-2] < cursor_y < dividers[-1]
            if has_rules:
                start, end = dividers[-2:]
            else:
                bounds = self._shaded_bounds(display, rows, cursor_y, columns)
                if bounds is None:
                    return None
                start, end = bounds
        if (not start < cursor_y < end or cursor_x < self.INPUT_COLUMN
                or SETUP_DIALOG.search("\n".join(rows[end + 1:]))):
            return None
        # Nearby standalone controls can belong to a shaded setup panel.
        # Earlier rows and phrases embedded in prose can be conversation history.
        if not has_rules and any(
            SETUP_DIALOG.fullmatch(row.strip().rstrip("?:."))
            for row in rows[max(0, start - 3):start]
        ):
            return None
        inner = rows[start + 1:end]
        if not inner or (inner[0] != "›" and not inner[0].startswith("› ")):
            return None
        if any(row and not row.startswith("  ") for row in inner[1:]):
            return None

        # Terminal padding beyond the cursor is indistinguishable from a space
        # in the text. Keep only the trailing spaces the cursor advanced over.
        padded = len(raw_rows[cursor_y]) - len(rows[cursor_y])
        visible_width = columns - padded
        cursor_row = cursor_y - start - 1
        inner[cursor_row] += " " * max(0, cursor_x - visible_width)
        content = tuple(row[self.INPUT_COLUMN:] for row in inner)
        empty = cursor_row == 0 and cursor_x == self.INPUT_COLUMN and content in self.EMPTY_ROWS
        return content, empty


def composer_contains_prompt(rows, prompt):
    """Match visible text and count each collapsed span once."""
    rendered = "\n".join(rows)
    positions = {0: 1}
    cursor = 0

    def match_literal(text):
        nonlocal positions
        for part in re.split(r"(\n)", text):
            if not part:
                continue
            candidates = {}
            for offset, paths in positions.items():
                if part == "\n":
                    ends = (offset, offset + 1) if prompt[offset:offset + 1] == " " else (offset,)
                else:
                    ends = (offset + len(part),) if prompt.startswith(part, offset) else ()
                for end in ends:
                    candidates[end] = min(2, candidates.get(end, 0) + paths)
            positions = candidates

    for marker in COLLAPSED_PASTE.finditer(rendered):
        match_literal(rendered[cursor:marker.start()])
        digits = marker[1].replace(",", "").replace("\n", "")
        if not digits or not (size := int(digits)):
            return False
        positions = {offset + size: paths for offset, paths in positions.items() if offset + size <= len(prompt)}
        cursor = marker.end()
    match_literal(rendered[cursor:])
    return positions.get(len(prompt)) == 1


def starts_automatically(definition):
    return definition.get("autoStart") is True and definition.get("elevated") is not True


def enqueue_client(clients, queue, item):
    """Disconnect a slow client when it cannot receive a complete stream."""
    try:
        queue.put_nowait(item)
        return True
    except asyncio.QueueFull:
        clients.discard(queue)
        while not queue.empty():
            queue.get_nowait()
        queue.put_nowait(("close", None))
        return False


class Pane:
    LIMIT = 2 * 1024 * 1024

    def __init__(self, definition, loop, spawn=None, *, instance_id=None, parser_diagnostics=None):
        self.definition, self.loop = definition, loop
        self.spawn = spawn
        self.instance_id = instance_id
        self.parser_diagnostics = parser_diagnostics
        self.session_generation = None
        self._quota_session = None
        self.process = None
        self._codex_composer = None
        self.status = "stopped"
        self.exit_code = None
        self.start_error = None
        self.clients = set()
        self.owner = None
        self.buffer = deque()
        self.buffer_size = 0
        self.lock = threading.Lock()
        self.input_gate = asyncio.Lock()
        self.action_gate = asyncio.Lock()
        self.job = None
        self.reader = None
        self.monitor = None
        self.bridge = None
        self.bridge_env = {}
        self.screen = None
        self.running_elevated = False

    def snapshot(self):
        result = {key: self.definition[key] for key in ("id", "title", "role")} | {"status": self.status}
        quota_pause = self.quota_pause
        if quota_pause is not None:
            result["quotaPause"] = quota_pause
        result["administrator"] = self.status == "running" and self.running_elevated
        if self.start_error:
            result["startError"] = self.start_error
        result["template"] = self.definition.get("template")
        result["autoStart"] = starts_automatically(self.definition)
        if self.definition.get("role") == "shell" and self.definition.get("shellType"):
            result["shellType"] = self.definition["shellType"]
            result["shellConfig"] = {"shell": self.definition["shellType"], "cwd": self.definition["cwd"],
                                     "command": self.definition.get("startupCommand", ""),
                                     "autoStart": starts_automatically(self.definition),
                                     "elevated": self.definition.get("elevated", False)}
            if self.definition.get("other") is True:
                result["shellConfig"]["other"] = True
        return result

    @property
    def quota_pause(self):
        session = self._quota_session
        if (self.status == "running" and session is not None
                and session.reporter.generation == self.session_generation
                and session.state is not None and session.state["state"] == PAUSED):
            return session.state.copy()
        return None

    def bind_quota_source(self, source, provider_session, reporter):
        """Bind once from an isolated, verified Claude bridge on the pane loop.

        The bridge must supply the source capability and a reporter already
        bound to this pane's generation. The default runtime has no such bridge.
        """
        if (source is None or not provider_session or self.status != "running"
                or not self.session_generation or reporter.generation != self.session_generation):
            return False
        if self._quota_session is not None:
            return False
        self._quota_session = PaneQuotaSession(source, provider_session, reporter)
        return True

    def observe_quota_hook(self, source, event):
        session = self._quota_session
        if (self.status != "running" or session is None
                or session.reporter.generation != self.session_generation
                or not session.observe(source, event)):
            return False
        for queue in tuple(self.clients):
            enqueue_client(self.clients, queue, ("quota_pause", session.state.copy()))
        return True

    def terminal_launch(self, generation=None):
        reserved = SESSION_ENV | {
            "TERMGRID_BRIDGE_PORT", "TERMGRID_BRIDGE_TOKEN", "TERMGRID_CMD_RAW", PARSER_DIAGNOSTICS_ENV,
        }
        environment = {(key.upper() if os.name == "nt" else key): value
                       for key, value in (os.environ | self.definition.get("env", {})).items()
                       if key.upper() not in reserved}
        environment["TERM"] = "xterm-256color"
        if self.instance_id and generation:
            environment.update(TERMGRID_INSTANCE_ID=self.instance_id, TERMGRID_PANE_ID=self.definition["id"],
                               TERMGRID_SESSION_GENERATION=generation)
        prepend = self.definition.get("pathPrepend", [])
        if prepend:
            environment["PATH"] = os.pathsep.join([*prepend, environment.get("PATH", "")])
        argv = self.definition["command"]
        startup = self.definition.get("startupCommand")
        if self.definition.get("role") == "shell" and startup:
            if self.definition.get("shellType") == "cmd":
                environment["TERMGRID_CMD_RAW"] = startup
            elif self.definition.get("shellType") == "powershell":
                argv = [*argv, "-Command", startup]
        return argv, environment

    def start(self, *, input_gate_held=False):
        if self.input_gate.locked() and not input_gate_held:
            raise PaneError("pane input is still in progress")
        if process_running(self.process):
            raise PaneError("pane is still running or stopping")
        generation = secrets.token_hex(16)
        if self.definition.get('elevated') is True:
            if (self.definition.get('role') != 'shell' or self.definition.get('other') is True
                    or self.definition.get('configuredShell') is True
                    or self.definition.get('shellType') not in ('cmd', 'powershell')):
                raise PaneError('Administrator mode is only available for terminal shells')
            self._start_elevated(generation)
            return
        if self.spawn is None:
            try:
                from winpty import PtyProcess
            except ImportError as exc:
                raise PaneError(str(exc)) from exc

            spawn = PtyProcess.spawn
        else:
            spawn = self.spawn
        from backend.winjob import spawn_gated_pty

        if getattr(sys, "frozen", False):
            root = Path(sys.executable).parent
            bootstrap_command = [
                str(root / "_bootstrap" / "python.exe"),
                str(root / "_bootstrap" / "pane_bootstrap.py"),
            ]
        else:
            python = Path(sys.executable)
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")
            bootstrap_command = [str(python), str(Path(__file__).with_name("pane_bootstrap.py"))]
        command, environment = self.terminal_launch(generation)
        environment.update(self.bridge_env)

        process, job, gate = spawn_gated_pty(
            spawn, bootstrap_command, command, cwd=self.definition["cwd"], env=environment,
            event_prefix="termgrid-",
        )
        self._attach_session(process, job, gate, generation, elevated=False)

    def _start_elevated(self, generation):
        from backend.elevated_process import ElevatedProcess, HelperJob, NoGate

        command, environment = self.terminal_launch(generation)
        try:
            process = ElevatedProcess(self.definition | {"command": command}, environment)
        except (OSError, RuntimeError, ValueError) as exc:
            # The helper reports protocol, launch and permission failures through these types.
            raise PaneError(str(exc)) from exc
        job, gate = HelperJob(process), NoGate()
        self._attach_session(process, job, gate, generation, elevated=True)

    def _attach_session(self, process, job, gate, generation, *, elevated):
        old_quota_session = self._quota_session
        self._quota_session = None
        if old_quota_session is not None:
            self.loop.call_soon_threadsafe(old_quota_session.close)
        screen = ScreenModel() if self.definition.get("ptyBridge") is True else None
        composer = None
        if screen is not None and "injectDelay" not in self.definition and launches_codex(self.definition["command"]):
            composer = CodexComposer(screen)
        with self.lock:
            self.process, self.job, self.session_generation = process, job, generation
            self.running_elevated = elevated
            self.screen = screen
            self._codex_composer = composer
            self.status = "running"
        self.exit_code = None
        self.buffer.clear()
        self.buffer_size = 0
        session = (
            self.parser_diagnostics.start_session(self.definition["id"], generation)
            if self.screen is not None and self.parser_diagnostics is not None else None
        )
        self.reader = threading.Thread(
            target=self._reader, args=(process, job, gate, screen, session, composer), daemon=True,
        )
        self.reader.start()
        self.monitor = threading.Thread(target=self._monitor, args=(process, job), daemon=True)
        self.monitor.start()

    def _monitor(self, process, job):
        try:
            process.wait()
        finally:
            # A pane may leave descendants alive after its main command exits.
            job.close()

    def _reader(self, process, job, gate, screen, session=None, composer=None):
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
                if composer is not None:
                    with self.lock:
                        composer.observe_output(text)
                self.loop.call_soon_threadsafe(self._publish, data)
        except (EOFError, OSError, RuntimeError):
            pass
        finally:
            if session is not None:
                self.parser_diagnostics.finish_session(session)
            job.close()
            gate.close()
            try:
                process.close(force=True)
            except (OSError, EOFError, RuntimeError):
                pass
            finally:
                # pywinpty 3.1 marks itself closed in isalive() without closing
                # its reader sockets, so close those even after process exit.
                for name in ("fileobj", "_server"):
                    stream = getattr(process, name, None)
                    if stream:
                        stream.close()
            try:  # noqa: SIM105 -- event loop shutdown is an expected lifecycle race
                self.loop.call_soon_threadsafe(self._exited, process)
            except RuntimeError:
                pass  # event loop is already closed during shutdown

    def _publish(self, data):
        if len(data) > self.LIMIT:
            data = data[-self.LIMIT :]
        self.buffer.append(data)
        self.buffer_size += len(data)
        while self.buffer_size > self.LIMIT:
            self.buffer_size -= len(self.buffer.popleft())
        for queue in tuple(self.clients):
            enqueue_client(self.clients, queue, ("bytes", data))

    def _exited(self, process):
        if self.process is not process:
            return
        if self.bridge:
            self.bridge.startup_finished.set()
        if self._quota_session is not None:
            self._quota_session.close()
            self._quota_session = None
        self.status = "exited" if self.status == "running" else "stopped"
        code = process.exitstatus
        self.exit_code = code
        for queue in tuple(self.clients):
            enqueue_client(self.clients, queue, ("exit", code))

    def stop(self, grace=5):
        process = self.process
        job = self.job
        if process and self.status == "running":
            with contextlib.suppress(OSError, EOFError):
                process.sendintr()

            def terminate_later():
                try:
                    if job:
                        job.close()
                except (OSError, EOFError):
                    pass

            timer = threading.Timer(grace, terminate_later)
            timer.daemon = True
            timer.start()
        self.status = "stopped"

    async def shutdown(self, grace=5, *, still_current: Callable[[], bool] | None = None):
        """Stop under the action gate, optionally requiring the same owned session.

        A browser stop interrupts the pane and schedules cleanup. A control
        stop verifies process ownership and waits for the exact session to exit.
        """
        process, job, bridge = self.process, self.job, self.bridge
        verified = still_current is not None
        if verified:
            if process is None:
                raise PaneError("Pane session changed or could not be verified")
            if not process_running(process):
                return "already_exited"
            if job is None:
                raise PaneError("The pane has no verified process ownership")

        bridge_grace = 2 if verified else min(2, grace)
        try:
            try:
                if bridge and (verified or process_running(process)):
                    bridge.request_shutdown()
                    await wait_for_process_exit(process, bridge_grace)
            finally:
                if not verified:
                    # The browser allows five seconds total before forcing cleanup.
                    self.stop(grace=grace - bridge_grace if bridge else grace)
                    await self._close_shutdown_bridge(bridge, verified=False)

            if still_current is None:
                return None
            if not still_current() or self.process is not process:
                raise PaneError("Pane session changed during stop")
            if process_running(process):
                await asyncio.wait_for(asyncio.to_thread(job.close), timeout=5)
                if not await wait_for_process_exit(process, grace):
                    raise PaneShutdownTimeout("Pane process exit could not be confirmed")
            self.status = "stopped"
            await self._close_shutdown_bridge(bridge, verified=True)
        except TimeoutError as exc:
            if not verified:
                raise
            raise PaneShutdownTimeout("Pane session stop timed out") from exc
        except PaneError:
            raise
        except (OSError, RuntimeError) as exc:
            if not verified:
                raise
            raise PaneError("The verified pane session could not be stopped") from exc
        return "stopped"

    async def _close_shutdown_bridge(self, bridge, *, verified):
        if not bridge:
            return
        if verified:
            await asyncio.wait_for(bridge.close(), timeout=2)
        self.bridge = None
        self.bridge_env = {}
        if not verified:
            await bridge.close()

    def write(self, data):
        with self.lock:
            if self.status != "running":
                raise RuntimeError("pane is not running")
            composer = self._codex_composer
            if composer is None:
                self.process.write(data)
                return
            count = None
            try:
                count = self.process.write(data)
            finally:
                # A failed or partial write may already have changed the composer.
                if count == len(data):
                    composer.observe_write(data)
                else:
                    composer.input_revision += 1

    def resize(self, cols, rows):
        if self.status == "running":
            with self.lock:
                self.process.setwinsize(rows, cols)
                if self.screen is not None:
                    self.screen.resize(cols, rows)

    def inject(self, text):
        # Untrusted chat text must not contain terminal control characters or
        # terminate bracketed paste early. Flatten line breaks to preserve words.
        text = "".join(" " if ord(c) < 32 or 127 <= ord(c) <= 159 else c for c in text)
        paste = "\x1b[200~" + text + "\x1b[201~"
        with self.lock:
            process = self.process
            if self.status != "running" or process is None:
                raise RuntimeError("pane is not running")
            composer = self._codex_composer
            if composer is None:
                base = self.definition.get("injectDelay", DEFAULT_INJECTION_BASE)
                process.write(paste)
                time.sleep(injection_delay(base, len(text)))
                if self.process is not process or self.status != "running":
                    raise RuntimeError("pane stopped during injection")
                process.write("\r")
                return
            revision = composer.input_revision

        def check_session():
            if (self.process is not process or self._codex_composer is not composer
                    or self.status != "running" or not process_running(process)):
                raise RuntimeError("pane stopped during injection")
            if composer.input_revision != revision:
                raise RuntimeError("interactive input cancelled the injection")

        deadline = time.monotonic() + CODEX_COMPOSER_TIMEOUT
        while time.monotonic() < deadline:
            with self.lock:
                check_session()
                if composer.cursor_answered:
                    frame = composer.frame()
                    if frame is not None and frame[1]:
                        process.write(paste)
                        break
            time.sleep(CODEX_FRAME_INTERVAL)
        else:
            raise RuntimeError("Codex composer readiness timed out")

        deadline = time.monotonic() + CODEX_PASTE_TIMEOUT
        previous = None
        stable_since = None
        while time.monotonic() < deadline:
            with self.lock:
                check_session()
                frame = composer.frame()
                now = time.monotonic()
                if frame != previous:
                    previous = frame
                    stable_since = (
                        now if frame is not None and not frame[1]
                        and composer_contains_prompt(frame[0], text) else None
                    )
                if stable_since is not None and now - stable_since >= CODEX_FRAME_STABILITY:
                    if process.write("\r") != 1:
                        raise RuntimeError("Codex submission write was incomplete")
                    return
            time.sleep(CODEX_FRAME_INTERVAL)
        raise RuntimeError("Codex paste readiness timed out")
