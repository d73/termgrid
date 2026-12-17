"""Explicit, paid-quota Windows smoke test against a disposable loopback MCP fixture."""

import argparse
import asyncio
import os
import secrets
import socket
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import uvicorn
from mcp.server.fastmcp import FastMCP

from backend.agent_runtime.host import Host
from backend.agent_runtime.transport import Pipe
from backend.pane_connections import PaneConnections


def marker_request(provider, message):
    """Only the fixture's zero-argument MCP call is eligible for automatic approval."""
    if provider == "claude":
        request = message.get("request", {})
        return request.get("tool_name") == "mcp__aichat__probe_marker" and request.get("input") == {}
    if provider == "agy":
        call = message.get("params", {}).get("toolCall", {})
        return call.get("rawInput") == {"Arguments": {}, "ServerName": "aichat", "ToolName": "probe_marker"}
    return False


async def exercise(provider, cwd, server):
    env = {
        k: v for k, v in os.environ.items() if not k.startswith("CODEX_") and "TOKEN" not in k and "API_KEY" not in k
    }
    args = ["wrapper", "--"]
    if provider == "codex":
        args += ["--no-daemon", "--approve-for-me", "--add-dir", cwd]
    pane = SimpleNamespace(
        definition={"cwd": cwd, "managedAgent": provider},
        status="running",
        terminal_launch=lambda generation: (args, env),
        session_generation=secrets.token_hex(16),
        connections=PaneConnections(),
        team_stopping=False,
    )
    host = Host(pane)

    if provider == "claude":
        send = host.send

        def fixture_send(message):
            if message.get("method") in ("session/new", "session/load"):
                message["params"]["_meta"] = {"claudeCode": {"options": {
                    "strictMcpConfig": True, "settingSources": ["project"], "tools": [], "chrome": False,
                }}}
            send(message)

        host.send = fixture_send

    def isolated(argv, cwd, env):
        if provider == "agy":
            argv.extend(["--gemini-dir", str(Path(cwd) / ".gemini")])
        return Pipe(argv, cwd, env)

    with patch("backend.agent_runtime.host.Pipe", isolated):
        host.start(f"http://127.0.0.1:{server.server_port}/mcp", getattr(server, "identity", None))
        s = host.session
        try:
            async with asyncio.timeout(100):
                if host.quota:
                    await asyncio.to_thread(server.bind, host.quota)
                    while s.state == "connecting":
                        await asyncio.sleep(0.05)
                    assert (
                        host.command(
                            dict(
                                version=1,
                                generation=s.generation,
                                id="first",
                                revision=s.revision,
                                action="send",
                                text="List the first 50 primes, no tools.",
                            )
                        )
                        == "queued"
                    )
                    while s.outcome == "queued" and provider != "agy":
                        await asyncio.sleep(0.02)
                    if provider == "agy":
                        await asyncio.sleep(0.3)
                    assert (
                        host.command(
                            dict(version=1, generation=s.generation, id="stop", revision=s.revision, action="interrupt")
                        )
                        == "queued"
                    )
                    while s.state == "working":
                        await asyncio.sleep(0.05)
                    print(provider, "interrupt", s.outcome, flush=True)
                    assert s.outcome == "cancelled"
                    await asyncio.to_thread(server.bind, host.quota)
                previous = None
                sent = False
                while True:
                    current = s.state, s.outcome, s.tool, bool(s.requests)
                    if current != previous:
                        print(provider, current, flush=True)
                        previous = current
                    if s.requests:
                        request = next(iter(s.requests.values()))
                        message, _ = s.adapter.pending[request["id"]]
                        if "Allow once" not in request["choices"] or not marker_request(provider, message):
                            raise RuntimeError("unrecognized approval, ending probe")
                        answer = dict(action="answer", request=request["id"], answer="Allow once")
                        if (
                            host.command(
                                dict(version=1, generation=s.generation, id="approval", revision=s.revision, **answer)
                            )
                            != "queued"
                        ):
                            raise RuntimeError("answer rejected")
                    if s.state == "offline":
                        raise RuntimeError("provider offline")
                    if s.state == "idle":
                        if sent:
                            if (
                                s.outcome != "completed"
                                or not server.called
                                or server.marker not in s.messages[-1]["text"]
                            ):
                                raise RuntimeError("MCP marker not verified")
                            print(provider, "MCP marker verified", flush=True)
                            if host.quota:
                                await asyncio.wait_for(asyncio.shield(host.quota.delivery), 8)
                                server.verify(s.generation)
                            break
                        sent = True
                        result = host.command(
                            dict(
                                version=1,
                                generation=s.generation,
                                id="probe",
                                revision=s.revision,
                                action="send",
                                text=(
                                    "Call only the aichat probe_marker tool once. "
                                    "Reply with just its exact output. Do not use other tools."
                                ),
                            ),
                            worker=True,
                        )
                        if result != "queued":
                            raise RuntimeError("prompt rejected")
                    await asyncio.sleep(0.1)
        finally:
            await host.close()
            print(
                provider,
                "called",
                server.called,
                "closed",
                host.pipe and host.pipe.process.poll(),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["codex", "claude", "agy"])
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    import sys

    sys.path.append(str(Path.cwd().parent / "aiChat"))
    from aichat.wrappers.mcp_proxy import McpIdentityProxy

    with (
        tempfile.TemporaryDirectory(prefix="tg-mcp-", dir=Path.cwd().parent / "Temp") as cwd,
        socket.socket() as listener,
    ):
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        proxy = McpIdentityProxy(f"http://127.0.0.1:{port}", "/mcp", "test", secrets.token_hex(16))
        proxy.start()
        stub = SimpleNamespace(marker=secrets.token_hex(8), called=False, server_port=proxy.port)
        mcp = FastMCP("aichat", host="127.0.0.1", port=port, stateless_http=True, json_response=True)

        @mcp.tool()
        def probe_marker() -> str:
            """Return a synthetic test marker."""
            stub.called = True
            return stub.marker

        app = mcp.streamable_http_app()
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            asyncio.run(exercise(args.provider, cwd, stub))
        finally:
            proxy.stop()
            server.should_exit = True
            thread.join(5)
