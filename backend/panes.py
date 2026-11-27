"""ConPTY pane lifecycle. Output stays in memory and is bounded per pane."""

import asyncio
import contextlib
import os
import secrets
import sys
import threading
import time
import tomllib
from collections import deque
from pathlib import Path, PureWindowsPath

from backend.screen_model import ScreenModel

AGENT_ROLES = ("claude", "antigravity", "codex")


def injection_delay(base, characters):
    """Allow more paste-processing time for longer prompts, with a bounded wait."""
    return base + min(8, characters / 1000)


def starts_automatically(definition):
    auto_start = definition.get("agentOverrides", {}).get("autoStart", definition.get("autoStart"))
    return auto_start is True and definition.get("elevated") is not True


def agent_wrapper_index(definition):
    command = definition["command"]
    if definition["role"] in AGENT_ROLES:
        # Direct and bundled wrapper commands place the provider after wrapper.py.
        for index, (arg, provider) in enumerate(zip(command, command[1:])):
            if index and provider == definition["role"] and Path(arg).name.lower() == "wrapper.py":
                return index
    return None


def agent_working_directory(definition):
    override = definition.get("agentOverrides", {}).get("cwd")
    if override is not None:
        return override
    cwd = definition["cwd"]
    wrapper_index = agent_wrapper_index(definition)
    if wrapper_index is None:
        return cwd
    wrapper = Path(cwd) / definition["command"][wrapper_index]
    try:
        with wrapper.with_name("config.toml").open("rb") as config:
            agents = tomllib.load(config).get("agents", {})
        agent = agents.get(definition["role"], {}) if isinstance(agents, dict) else {}
        if not isinstance(agent, dict):
            return cwd
        return str((Path(cwd) / agent.get("cwd", ".")).resolve())
    except (OSError, RuntimeError, TypeError, ValueError):
        return cwd


def pane_launch_command(definition):
    command, cwd = definition["command"], definition["cwd"]
    override = definition.get("agentOverrides", {}).get("cwd")
    if override is None:
        return command, cwd
    wrapper_index = agent_wrapper_index(definition)
    if wrapper_index is None:
        return command, override
    position = wrapper_index + 2
    return [*command[:position], "--working-directory", override, *command[position:]], cwd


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

    def __init__(self, definition, loop, spawn=None):
        self.definition, self.loop = definition, loop
        self.spawn = spawn
        self.process = None
        self.status = "stopped"
        self.exit_code = None
        self.start_error = None
        self.clients = set()
        self.owner = None
        self.buffer = deque()
        self.buffer_size = 0
        self.lock = threading.Lock()
        self.input_gate = asyncio.Lock()
        self.job = None
        self.reader = None
        self.monitor = None
        self.bridge = None
        self.bridge_env = {}
        self.screen = ScreenModel()
        self.running_elevated = False

    def snapshot(self):
        result = {key: self.definition[key] for key in ("id", "title", "role")} | {"status": self.status}
        result["administrator"] = self.status == "running" and self.running_elevated
        if self.start_error:
            result["startError"] = self.start_error
        command = self.definition.get("command", [])
        if self.definition.get("role") in ("cmd", "shell", "custom") and command:
            executable = PureWindowsPath(command[0]).stem.lower()
            shell_type = {"cmd": "cmd", "powershell": "powershell", "pwsh": "powershell"}.get(executable)
            if shell_type:
                result["shellType"] = shell_type
        if self.definition.get("role") != "shell" and "--name" in command and command.index("--name") + 1 < len(command):
            result["agentName"] = command[command.index("--name") + 1]
        if self.definition["role"] in AGENT_ROLES and "cwd" in self.definition:
            result["agentConfig"] = {"cwd": agent_working_directory(self.definition),
                                     "autoStart": starts_automatically(self.definition)}
            result["displayName"] = self.definition.get("agentOverrides", {}).get("displayName")
        if self.definition.get("role") == "shell" and self.definition.get("shellType"):
            result["shellConfig"] = {"shell": self.definition["shellType"], "cwd": self.definition["cwd"],
                                     "command": self.definition.get("startupCommand", ""),
                                     "autoStart": starts_automatically(self.definition),
                                     "elevated": self.definition.get("elevated", False)}
            if self.definition.get("other") is True:
                result["shellConfig"]["other"] = True
        return result

    def start(self, *, input_gate_held=False):
        if self.input_gate.locked() and not input_gate_held:
            raise RuntimeError("pane input is still in progress")
        if self.process and self.process.isalive():
            raise RuntimeError("pane is still running or stopping")
        if self.definition.get('elevated') is True:
            if (self.definition.get('role') != 'shell' or self.definition.get('other') is True
                    or self.definition.get('configuredShell') is True
                    or self.definition.get('shellType') not in ('cmd', 'powershell')):
                raise ValueError('Administrator mode is only available for terminal shells')
            self._start_elevated()
            return
        if self.spawn is None:
            from winpty import PtyProcess

            spawn = PtyProcess.spawn
        else:
            spawn = self.spawn
        # Gate the bootstrap until it is in its kill-on-close job: otherwise a
        # fast wrapper can create descendants before assignment.
        from backend.winjob import Gate, Job

        name = "Local\\termgrid-" + secrets.token_hex(16)
        job, gate, process = None, None, None
        try:
            job, gate = Job(), Gate(name)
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
            environment = os.environ.copy()
            environment.pop("TERMGRID_BRIDGE_PORT", None)
            environment.pop("TERMGRID_BRIDGE_TOKEN", None)
            environment.pop("TERMGRID_CMD_RAW", None)
            environment.update(self.definition.get("env", {}))
            if self.definition.get("role") != "shell" or self.definition.get("shellType") != "cmd":
                environment.pop("TERMGRID_CMD_RAW", None)
            environment["TERM"] = "xterm-256color"
            prepend = self.definition.get("pathPrepend", [])
            if prepend:
                environment["PATH"] = os.pathsep.join([*prepend, environment.get("PATH", "")])
            environment.update(self.bridge_env)
            command, cwd = pane_launch_command(self.definition)
            spawn_command = [*bootstrap_command, name, *command]
            process = spawn(
                spawn_command,
                cwd=cwd,
                dimensions=(30, 100),
                env=environment,
            )
            job.assign(process.pid)
            gate.release()
        except Exception:
            if job:
                job.close()
            if process:
                process.close(force=True)
            if gate:
                gate.close()
            raise
        self.process, self.job = process, job
        self.running_elevated = False
        self.status = "running"
        self.screen = ScreenModel()
        self.exit_code = None
        self.buffer.clear()
        self.buffer_size = 0
        self.reader = threading.Thread(target=self._reader, args=(self.process, job, gate, self.screen), daemon=True)
        self.reader.start()
        self.monitor = threading.Thread(target=self._monitor, args=(self.process, job), daemon=True)
        self.monitor.start()

    def _start_elevated(self):
        from backend.elevated_process import ElevatedProcess, HelperJob, NoGate

        environment = os.environ.copy()
        environment.pop('TERMGRID_BRIDGE_PORT', None)
        environment.pop('TERMGRID_BRIDGE_TOKEN', None)
        environment.pop('TERMGRID_CMD_RAW', None)
        environment.update(self.definition.get('env', {}))
        if self.definition.get('shellType') != 'cmd':
            environment.pop('TERMGRID_CMD_RAW', None)
        environment['TERM'] = 'xterm-256color'
        prepend = self.definition.get('pathPrepend', [])
        if prepend:
            environment['PATH'] = os.pathsep.join([*prepend, environment.get('PATH', '')])
        process = ElevatedProcess(self.definition, environment)
        job, gate = HelperJob(process), NoGate()
        self.process, self.job = process, job
        self.status = 'running'
        self.running_elevated = True
        self.screen = ScreenModel()
        self.exit_code = None
        self.buffer.clear()
        self.buffer_size = 0
        self.reader = threading.Thread(target=self._reader, args=(process, job, gate, self.screen), daemon=True)
        self.reader.start()
        self.monitor = threading.Thread(target=self._monitor, args=(process, job), daemon=True)
        self.monitor.start()

    def _monitor(self, process, job):
        try:
            process.wait()
        finally:
            # A pane may leave descendants alive after its main command exits.
            job.close()

    def _reader(self, process, job, gate, screen):
        try:
            while True:
                text = process.read(4096)
                if not text:
                    continue
                data = text.encode("utf-8", errors="replace")
                # pyte parses on the pane reader thread, not the asyncio loop.
                screen.feed(data)
                self.loop.call_soon_threadsafe(self._publish, data)
        except (EOFError, OSError, RuntimeError):
            pass
        finally:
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

    def write(self, data):
        if self.status != "running":
            raise RuntimeError("pane is not running")
        with self.lock:
            self.process.write(data)

    def resize(self, cols, rows):
        if self.status == "running":
            with self.lock:
                self.process.setwinsize(rows, cols)
                self.screen.resize(cols, rows)

    def inject(self, text):
        # Untrusted chat text must not contain terminal control characters or
        # terminate bracketed paste early. Flatten line breaks to preserve words.
        text = "".join(" " if ord(c) < 32 or 127 <= ord(c) <= 159 else c for c in text)
        # Hold the same lock as interactive typing so it cannot split a paste.
        with self.lock:
            process = self.process
            if self.status != "running" or process is None:
                raise RuntimeError("pane is not running")
            process.write("\x1b[200~" + text + "\x1b[201~")
            time.sleep(injection_delay(self.definition.get("injectDelay", 2), len(text)))
            if self.process is not process or self.status != "running":
                raise RuntimeError("pane stopped during injection")
            process.write("\r")
