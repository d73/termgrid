"""Provider ownership is scoped to a single authenticated wrapper and pane launch."""

import asyncio
import logging
import queue
import time

from backend.agent_runtime.adapters import ACP, launch
from backend.agent_runtime.quota import ManagedQuota
from backend.agent_runtime.session import Session
from backend.agent_runtime.transport import Pipe

log = logging.getLogger(__name__)

SYSTEM_ENV = frozenset({
    "APPDATA", "COMMONPROGRAMFILES", "COMPUTERNAME", "COMSPEC", "HOME", "HOMEDRIVE",
    "HOMEPATH", "LANG", "LOCALAPPDATA", "PATH", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "TERM", "TMP", "USERDOMAIN",
    "USERNAME", "USERPROFILE", "WINDIR",
})
PROVIDER_ENV = {
    "agy": frozenset({"GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_REGION"}),
    "claude": frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CONFIG_DIR"}),
    "codex": frozenset({"CODEX_HOME", "OPENAI_API_KEY", "OPENAI_BASE_URL"}),
}


class Host:
    def __init__(self, pane):
        self.pane = pane
        self.task = None
        self.pipe = None
        self.session = None
        self.stopping = False
        self.revision = -1
        self.quota = None

    def start(self, proxy, identity=None):
        if self.task or self.stopping or self.pane.status != "running":
            raise ValueError("already bound or stopped")
        provider = self.pane.definition["managedAgent"]
        command, env = self.pane.terminal_launch(self.pane.session_generation)
        allowed = SYSTEM_ENV | PROVIDER_ENV[provider]
        env = {key.upper(): value for key, value in env.items() if key.upper() in allowed}
        args = command[command.index("--") + 1 :] if "--" in command else []
        argv, opts = launch(provider, args, proxy, self.pane.definition.get("mode", "stream"))
        # Only the same pane object, workspace, launch policy and room registration can resume.
        self.binding = (identity, provider, tuple(command), self.pane.definition["cwd"])
        prior = getattr(self.pane, "managed_checkpoint", None)
        self.resume = None
        interrupted = False
        if identity and prior and prior[0] == self.binding:
            _, self.resume, interrupted = prior
        adapter = ACP(self.send, self.emit, provider)
        self.session = Session(self.pane.session_generation, provider, adapter,
                               verbosity=self.pane.definition.get("verbosity", "verbose"))
        if isinstance(identity, str):
            port, _, uid = identity.partition("/")
            if port.isdecimal() and 0 < int(port) <= 65535 and uid:
                self.quota = ManagedQuota(port, uid, self.session.generation)
        if interrupted:
            self.session.incident = "reconcile"
        self.task = asyncio.create_task(self.run(argv, env, proxy, opts))
        self.publish()

    def send(self, message):
        if self.pipe is None or self.stopping:
            raise ConnectionError
        self.pipe.send(message)

    def _current(self):
        return self.session is not None and self.session.generation == self.pane.session_generation

    def emit(self, name, value):
        if self.session is not None and self._current() and not self.stopping:
            self.session.event(name, value)
            if self.quota:
                self.quota.observe(name, value, self.session)
            if name == "end" and self.pane.status == "running" and not self.pane.team_stopping:
                self.session.advance()

    def wrapper_snapshot(self):
        """Expose one actionable request to the registered wrapper, never the transcript."""
        session = self.session
        if session is None:
            raise ValueError("managed session unavailable")
        snapshot = session.snapshot(public=True)
        if self.quota and session.state != "offline":
            snapshot["quota_binding"] = self.quota.binding
        if session.requests and not session.interrupting:
            snapshot["request"] = next(iter(session.requests.values()))
        return snapshot

    def publish(self):
        if self.session is None or not self._current() or self.session.revision == self.revision:
            return
        self.revision = self.session.revision
        data = self.session.snapshot()
        self.pane.connections.broadcast("managed", data)

    def command(self, data, *, worker=False):
        if (
            self.stopping
            or not self.session
            or self.pane.status != "running"
            or self.pane.team_stopping
            or self.session.generation != self.pane.session_generation
        ):
            return "offline"
        try:
            result = self.session.command(data, worker=worker)
        except (OSError, queue.Full, ValueError):
            self.stopping = True
            self.session.event("disconnect")
            result = "delivery_unknown"
        self.publish()
        return result

    async def run(self, argv, env, proxy, opts):
        cwd = self.pane.definition["cwd"]
        session = self.session
        if not session:
            return
        try:
            self.pipe = await asyncio.to_thread(Pipe, argv, cwd, env)
            if self.stopping:
                return
            session.adapter.start(cwd, proxy, opts, self.resume)
            deadline = time.monotonic() + 60
            while not self.stopping and self._current() and self.pane.status == "running":
                if session.state == "connecting" and time.monotonic() > deadline:
                    raise TimeoutError
                msg = await asyncio.to_thread(self.pipe.read)
                if msg is None:
                    continue
                session.adapter.receive(msg)
                for _ in range(63):
                    try:
                        msg = self.pipe.inbox.get_nowait()
                    except queue.Empty:
                        break
                    session.adapter.receive(msg)
                self.publish()
        except Exception as exc:
            log.warning("Managed provider stopped (%s)", type(exc).__name__)
        finally:
            if self._current() and session.adapter.session and "resume" in session.adapter.capabilities:
                self.pane.managed_checkpoint = (
                    self.binding,
                    session.adapter.session,
                    session.state == "working" or session.outcome == "delivery_unknown" or bool(session.incident),
                )
            session.event("disconnect")
            self.publish()
            if self.quota:
                await self.quota.close()
            if self.pipe:
                await asyncio.to_thread(self.pipe.close)

    async def close(self):
        self.stopping = True
        if self.task:
            await asyncio.shield(self.task)
