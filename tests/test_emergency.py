"""No live providers, room state or credentials."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from backend.agent_runtime.adapters import ACP
from backend.agent_runtime.host import Host
from backend.agent_runtime.session import Session
from backend.emergency import NOTICE, Brake


class Emergency(unittest.IsolatedAsyncioTestCase):
    async def test_control_uses_bound_room_only(self):
        from unittest.mock import AsyncMock

        from backend.api.settings_routes import emergency

        with tempfile.TemporaryDirectory() as root:
            brake = Brake(1234, root)
            pane = SimpleNamespace(bridge=SimpleNamespace(host=SimpleNamespace(brake=brake)))
            state = SimpleNamespace(panes={"agent": pane, "shell": SimpleNamespace(bridge=None)})
            req = SimpleNamespace(method="POST", json=AsyncMock(return_value={"action": "stop", "tokens": {}}))
            result = await emergency(req, state)
            self.assertTrue(brake.held())
            self.assertEqual(list(result["tokens"]), ["room-1234"])
            req.json.return_value = {"action": "resume", **result}
            await emergency(req, state)
            self.assertFalse(brake.held())

    @unittest.skipUnless(sys.platform == "win32", "Windows Job Object")
    async def test_disposable_provider_cancel_restart_and_queue(self):
        script = """
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    method = msg['method']
    with open('events', 'a') as out:
        print(method, file=out)
    if method == 'initialize':
        result = dict(protocolVersion=1, agentCapabilities=dict(mcpCapabilities=dict(http=True), loadSession=True))
    elif method in ('session/new', 'session/load'):
        result = dict(sessionId='demo')
    else:
        continue
    print(json.dumps(dict(id=msg['id'], result=result)), flush=True)
"""
        with tempfile.TemporaryDirectory() as root:
            pane = SimpleNamespace(session_generation="g", connections=Mock(), status="running",
                                   team_stopping=False, definition={"cwd": root})
            host = Host(pane)
            host.binding = ("test",)
            host.brake = Brake(1234, root)
            host.resume = None
            session = host.session = Session("g", "codex", ACP(host.send, host.emit, "codex"))
            host.task = asyncio.create_task(host.run([sys.executable, "-I", "-c", script],
                                                     dict(os.environ), "http://127.0.0.1:1234/mcp", {}))

            async def wait_for(predicate):
                async with asyncio.timeout(10):
                    while not predicate():
                        await asyncio.sleep(.025)

            try:
                await wait_for(lambda: session.state == "idle")
                for action, text in (("send", "original"), ("queue", "remaining")):
                    self.assertEqual(host.command(dict(action=action, text=text, id=text, generation="g",
                                                       version=1, revision=session.revision)), "queued")
                original = host.pipe.process
                token = host.brake.update("stop")
                await wait_for(lambda: host.held and host.pipe is None)
                self.assertIsNotNone(original.poll())
                events = Path(root, "events")
                self.assertIn("session/cancel", events.read_text())
                host.brake.update("resume", token)
                await wait_for(lambda: events.read_text().count("session/prompt") == 2)
                self.assertIn("session/load", events.read_text())
                self.assertEqual(session.command_id, "remaining")
            finally:
                await host.close()

    async def test_scope_stale_and_fast_resume(self):
        with tempfile.TemporaryDirectory() as root:
            client, host = Brake(1234, root), Brake(1234, root)
            self.assertFalse(host.trip())
            old = client.update("stop")
            current = client.update("stop")
            self.assertEqual(client.update("resume", old), current)
            self.assertFalse(Brake(1235, root).held())
            self.assertIsNone(client.update("resume", current))
            self.assertTrue(host.trip())
            self.assertFalse(host.trip())

    async def test_kill_and_resume_unsent_only(self):
        with tempfile.TemporaryDirectory() as root:
            host = Host(SimpleNamespace(session_generation="g", connections=Mock(), status="running",
                                        team_stopping=False))
            host.brake = Brake(1234, root)
            adapter = Mock(session="s", capabilities=["resume"])
            session = host.session = Session("g", "codex", adapter)
            session.event("ready", "s")
            session.command(dict(version=1, revision=session.revision, generation="g", id="a",
                                 action="send", text="original"))
            for item in ("second", "third"):
                session.command(dict(version=1, revision=session.revision, generation="g", id=item,
                                     action="queue", text=item))
            pipe = host.pipe = Mock()
            token = host.brake.update("stop")
            self.assertEqual(host.command({}, worker=True), "busy")
            task = asyncio.create_task(host.emergency_stop())
            async with asyncio.timeout(3):
                while host.pipe:
                    await asyncio.sleep(.01)
            adapter.interrupt.assert_called_once()
            pipe.job.close.assert_called_once()
            self.assertEqual(session.messages[-1]["text"], NOTICE)
            self.assertFalse(host.wrapper_snapshot()["ready"])
            host.brake.update("resume", token)
            await asyncio.wait_for(task, 2)
            self.assertEqual(host.resume, "s")
            session.adapter = Mock(capabilities=[])
            host.emit("ready", "s")
            session.adapter.prompt.assert_called_once_with("second")
            host.emit("end", "completed")
            self.assertEqual([c.args[0] for c in session.adapter.prompt.call_args_list], ["second", "third"])
            self.assertFalse(session.followups)
