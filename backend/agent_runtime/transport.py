"""Bounded JSON lines over private pipes, with Windows process-tree containment."""

import json
import logging
import os
import queue
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

MAX_FRAME = 4 * 1024 * 1024
log = logging.getLogger(__name__)


def resolve_adapter(argv, env):
    """Prefer native adapters. Run npm packages through Node without a command shell."""
    name = argv[0]
    if name not in ("codex-acp", "claude-agent-acp"):
        return argv
    native = find_on_path(name + ".exe", env)
    if native:
        return [native, *argv[1:]]
    shim = find_on_path(name + ".cmd", env)
    roots = [Path(shim).parent] if shim else []
    if env.get("APPDATA"):
        roots.append(Path(env["APPDATA"]) / "npm")
    for root in roots:
        entry = root / "node_modules" / "@agentclientprotocol" / name / "dist" / "index.js"
        if entry.is_absolute() and entry.is_file():
            return ["node.exe", str(entry), *argv[1:]]
    raise FileNotFoundError(name)


def find_on_path(name, env):
    for entry in env.get("PATH", "").split(os.pathsep):
        directory = Path(entry.strip('"'))
        candidate = directory / name
        if directory.is_absolute() and candidate.is_file():
            return str(candidate)
    return None


class Pipe:
    def __init__(self, argv, cwd, env):
        from backend.winjob import spawn_gated

        self.inbox = queue.Queue(maxsize=256)
        self.outbox = queue.Queue(maxsize=16)
        self.dead = threading.Event()
        self.closed = threading.Event()
        argv = resolve_adapter(argv, env)
        adapter = Path(argv[0])
        executable = str(adapter) if adapter.is_absolute() and adapter.is_file() else None
        if not adapter.is_absolute():
            executable = find_on_path(f"{adapter.stem}.exe", env)
        if not executable or not executable.lower().endswith(".exe"):
            raise FileNotFoundError(argv[0])
        python = Path(sys.executable)
        if getattr(sys, "frozen", False):
            python = python.parent / "_bootstrap" / "python.exe"
            bootstrap = python.with_name("pane_bootstrap.py")
        else:
            bootstrap = Path(__file__).resolve().parents[1] / "pane_bootstrap.py"
            if python.name.lower() == "pythonw.exe":
                python = python.with_name("python.exe")

        def spawn(args):
            return subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

        self.process, self.job, gate = spawn_gated(
            spawn,
            lambda p: p.kill(),
            [str(python), "-I", str(bootstrap)],
            ["--hidden", executable, *argv[1:]],
            event_prefix="TermGridAgent",
        )
        self.gate = gate
        self.threads = [threading.Thread(target=f, daemon=True) for f in (self._read, self._write)]
        for thread in self.threads:
            thread.start()

    def _read(self):
        try:
            while not self.closed.is_set():
                line = self.process.stdout.readline(MAX_FRAME + 1)
                if not line:
                    break
                if len(line) > MAX_FRAME:
                    log.warning("Managed provider exceeded frame size limit")
                    break
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    log.warning("Managed provider sent a non-object frame")
                    break
                # Slow the provider during bursts without losing a protocol event.
                while not self.closed.is_set():
                    try:
                        self.inbox.put(msg, timeout=0.1)
                        break
                    except queue.Full:
                        continue
        except (OSError, ValueError, RecursionError) as exc:
            if not self.closed.is_set():
                log.warning("Managed provider read failed (%s)", type(exc).__name__)
        finally:
            self.dead.set()

    def _write(self):
        try:
            while not self.closed.is_set():
                packet = self.outbox.get()
                if packet is None:
                    break
                self.process.stdin.write(packet)
                self.process.stdin.flush()
        except (OSError, ValueError):
            self.dead.set()
        finally:
            self.process.stdin.close()

    def send(self, msg):
        packet = json.dumps(msg, allow_nan=False).encode() + b"\n"
        if len(packet) > MAX_FRAME or self.dead.is_set() or self.closed.is_set():
            raise ConnectionError("provider unavailable")
        self.outbox.put_nowait(packet)

    def read(self, timeout=0.2):
        try:
            return self.inbox.get(timeout=timeout)
        except queue.Empty:
            if self.dead.is_set():
                raise EOFError from None
            return None

    def close(self):
        self.closed.set()
        with suppress(queue.Full):
            self.outbox.put_nowait(None)
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        finally:
            self.job.close()
            self.gate.close()
        self.process.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=1)
        self.process.stdout.close()
