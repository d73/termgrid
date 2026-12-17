"""Exercise the two local repositories together with a simulated provider and no account."""

import asyncio
import os
import queue
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.bridge import PaneBridge
from backend.pane_connections import PaneConnections


class Fixture:
    def __init__(self, argv, cwd, env):
        self.inbox = queue.Queue()
        self.closed = False
        self.resumed = argv[-2:] == ["--resume", "demo"]
        assert "TERMGRID_BRIDGE_TOKEN" not in env

    def read(self):
        try:
            return self.inbox.get(timeout=0.1)
        except queue.Empty:
            return None

    def send(self, data):
        if data.get("request_id") == "cancel":
            self.inbox.put({"type": "result", "session_id": "demo", "is_error": True})
        elif data["type"] == "control_request":
            self.inbox.put({"type": "control_response", "response": {"subtype": "success", "request_id": "init"}})
        elif data["type"] == "user":
            self.inbox.put({"type": "system", "subtype": "init", "session_id": "demo"})
            if self.resumed or data["message"]["content"] == "queued follow-up":
                assert data["message"]["content"] == ("reconcile" if self.resumed else "queued follow-up")
                self.inbox.put({"type": "result", "session_id": "demo", "is_error": False})
                return
            self.inbox.put(
                {
                    "type": "control_request",
                    "request_id": "provider-request",
                    "request": {"subtype": "can_use_tool", "tool_name": "Read", "input": {"path": "demo"}},
                }
            )
        elif data["type"] == "control_response":
            assert data["response"]["response"]["behavior"] == "deny"
            self.inbox.put({"type": "result", "session_id": "demo", "is_error": False})
        else:
            raise AssertionError("unexpected provider message")

    def close(self):
        self.closed = True


async def check():
    pane = SimpleNamespace(
        definition={"managedAgent": "claude", "cwd": "."},
        status="running",
        session_generation="synthetic",
        input_gate=asyncio.Lock(),
        terminal_launch=lambda _: ([], dict(os.environ)),
        connections=PaneConnections(),
        team_stopping=False,
    )
    answer = await exercise(pane)
    pane.session_generation = "restarted"
    await exercise(pane, answer)
    print("PASS: assignment, denial, duplicate rejection, cancellation, restart, reconciliation and shutdown")


async def exercise(pane, prior_answer=None):
    from unittest.mock import AsyncMock

    from aichat.server.web_routes.identity import IdentityHandlers
    from aichat.wrappers.managed import run_managed

    bridge = PaneBridge(pane)
    env = await bridge.start()
    state = {}
    agent = dict(identity_id="one", state="active", epoch=1)
    room = SimpleNamespace(
        runtime_requests={},
        operator_for=lambda _: "test",
        get_registry=lambda: SimpleNamespace(get_instance=lambda _: agent),
    )
    with patch("backend.agent_runtime.host.Pipe", Fixture), patch.dict(os.environ, env):
        wrapper = asyncio.create_task(
            asyncio.to_thread(
                run_managed,
                "http://127.0.0.1:1234/mcp",
                lambda send: state.update(send=send),
                lambda checker: state.update(checker=checker),
                lambda: "one",
                1234,
            )
        )
        try:
            async with asyncio.timeout(10):
                while not state.get("checker") or state["checker"]() is not False:
                    if wrapper.done():
                        await wrapper
                        raise RuntimeError("wrapper stopped")
                    await asyncio.sleep(0.05)
                checker = state["checker"]
                host = bridge.host

                def command(action):
                    return host.command(
                        dict(
                            version=1,
                            generation=pane.session_generation,
                            revision=host.session.revision,
                            id=action,
                            action=action,
                            text="queued follow-up" if action == "queue" else "reconcile",
                        )
                    )

                if prior_answer:
                    assert host.pipe.resumed and checker.label() == "Check prior work"
                    assert not checker.resolve(prior_answer)
                    assert not await asyncio.to_thread(state["send"], "unwanted replay")
                    assert command("send") == "queued"
                    while not checker.input_ready():
                        await asyncio.sleep(0.05)
                    assert checker.state["outcome"] == "completed"
                    return None
                assert await asyncio.to_thread(state["send"], "synthetic assignment")
                while not checker.pending():
                    await asyncio.sleep(0.05)
                item = checker.pending()
                assert checker.label() == "Waiting for approval"
                IdentityHandlers.update_runtime_request(room, agent, item)
                request = SimpleNamespace(json=AsyncMock(return_value={"item": item, "answer": "Deny"}))
                response = await IdentityHandlers.runtime_action(room, "test", request)
                assert response.status_code == 200
                answer = IdentityHandlers.update_runtime_request(room, agent, item)
                assert command("queue") == "queued"
                assert "queue" not in host.wrapper_snapshot()
                while checker.state["revision"] != host.session.revision:
                    await asyncio.sleep(0.05)
                assert await asyncio.to_thread(checker.resolve, answer)
                while not checker.input_ready():
                    await asyncio.sleep(0.05)
                assert checker.state["outcome"] == "completed"
                assert host.session.messages[-1]["text"] == "queued follow-up"
                assert host.session.messages[-1]["source"] == "terminal"
                assert not checker.resolve(answer)
                assert await asyncio.to_thread(state["send"], "cancel me")
                while not checker.pending():
                    await asyncio.sleep(0.05)
                assert command("interrupt") == "queued"
                while not checker.input_ready():
                    await asyncio.sleep(0.05)
                assert checker.state["outcome"] == "cancelled"
                assert await asyncio.to_thread(state["send"], "simulate interrupted work")
                while not checker.pending():
                    await asyncio.sleep(0.05)
        finally:
            bridge.request_shutdown()
            await asyncio.wait_for(wrapper, 5)
            await bridge.close()
            assert bridge.host.pipe.closed
        return answer


if __name__ == "__main__":
    sys.path.append(str(Path.cwd().parent / "aiChat"))
    asyncio.run(check())
