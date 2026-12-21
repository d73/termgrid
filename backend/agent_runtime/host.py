"""Provider ownership is scoped to a single authenticated wrapper and pane launch."""

import asyncio
import logging
import queue
import time

from backend.agent_runtime.adapters import ACP, launch
from backend.agent_runtime.quota import ManagedQuota
from backend.agent_runtime.session import Session
from backend.agent_runtime.transport import Pipe
from backend.emergency import NOTICE, Brake
from backend.paths import app_root
from backend.team_catalog import acp_models, remember_acp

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
        self.brake = None
        self.held = False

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
                self.brake = Brake(port)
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
            if name == "ready" and self.session.paused == "emergency" and not self.blocked():
                self.session.resume_queue()
            if (name == "end" and self.pane.status == "running" and not self.pane.team_stopping
                    and not self.blocked()):
                self.session.advance()

    def blocked(self):
        return self.held or bool(self.brake and self.brake.held())

    def wrapper_snapshot(self):
        """Expose one actionable request to the registered wrapper, never the transcript."""
        session = self.session
        if session is None:
            raise ValueError("managed session unavailable")
        snapshot = session.snapshot(public=True)
        if self.quota and session.state != "offline":
            snapshot["quota_binding"] = self.quota.binding
        snapshot["chatReady"] = not self.blocked() and bool(
            session.chat_action(getattr(self.pane, "managed_turn_action", "queue"))
        )
        if self.blocked():
            snapshot["ready"] = False
        elif session.requests and not session.interrupting:
            snapshot["request"] = next(iter(session.requests.values()))
        return snapshot

    def publish(self):
        if self.session is None or not self._current() or self.session.revision == self.revision:
            return
        self.revision = self.session.revision
        data = self.session.snapshot()
        self.pane.connections.broadcast("managed", data)

    def command(self, data, *, worker=False):
        if self.blocked():
            return "busy"
        if (
            self.stopping
            or not self.session
            or self.pane.status != "running"
            or self.pane.team_stopping
            or self.session.generation != self.pane.session_generation
        ):
            return "offline"
        try:
            result = self.session.command(
                data, worker=worker, turn_action=getattr(self.pane, "managed_turn_action", "queue")
            )
        except (OSError, queue.Full, ValueError):
            self.stopping = True
            self.session.event("disconnect")
            result = "delivery_unknown"
        self.publish()
        return result

    async def emergency_stop(self):
        """Keep the authenticated wrapper and unsent queue, retire only this ACP tree."""
        session = self.session
        brake = self.brake
        if session is None or brake is None:
            raise RuntimeError("Emergency stop requires a bound managed session")
        self.held = True
        if session.state == "working":
            try:
                session.adapter.interrupt()
            except (OSError, ValueError, queue.Full):
                log.warning("Interrupt unavailable, enforcing provider shutdown")
        session.suspend(NOTICE)
        self.publish()
        if self.pipe:
            # Give the writer a chance to flush cancel. Never wait for an ACP reply.
            await asyncio.sleep(.15)
            self.resume = session.adapter.session if "resume" in session.adapter.capabilities else None
            self.pipe.job.close()
            await asyncio.to_thread(self.pipe.close)
            self.pipe = None
        while self._current() and not self.stopping and brake.held():
            await asyncio.sleep(.2)
        session.adapter = ACP(self.send, self.emit, session.provider)
        self.held = False

    async def run(self, argv, env, proxy, opts):
        cwd = self.pane.definition["cwd"]
        session = self.session
        if not session:
            return
        deadline = time.monotonic() + 60
        try:
            while not self.stopping and self._current() and self.pane.status == "running":
                if self.brake and self.brake.trip():
                    await self.emergency_stop()
                    continue
                if not self.pipe:
                    self.pipe = await asyncio.to_thread(Pipe, argv, cwd, env)
                    if self.stopping:
                        break
                    if self.brake and self.brake.trip():
                        await self.emergency_stop()
                        continue
                    session.adapter.start(cwd, proxy, opts, self.resume)
                    deadline = time.monotonic() + 60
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
                if session.adapter.catalog_replies:
                    models = [model for reply in session.adapter.catalog_replies for model in acp_models(reply)]
                    session.adapter.catalog_replies.clear()
                    await asyncio.to_thread(remember_acp, app_root(), session.provider, models)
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
