"""Manual Windows integration probe. Uses installed accounts and consumes plan quota."""

import argparse
import os
import secrets
import tempfile
import time
from pathlib import Path

from backend.agent_runtime.transport import Pipe


def launch(provider, cwd, resume):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CODEX_", "TERMGRID_")) and "TOKEN" not in k and "API_KEY" not in k
    }
    if provider == "codex":
        args = ["codex", "app-server", "-c", "mcp_servers={}", "-c", "plugins={}", "--disable", "hooks"]
    elif provider == "agy":
        args = ["agy", "acp", "--include-default-customizations=false", "--disable-telemetry"]
    else:
        args = [
            "claude",
            "-p",
            "--verbose",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--safe-mode",
            "--strict-mcp-config",
            "--no-chrome",
            "--tools",
            "",
            "--permission-prompts",
            "host",
        ]
        if resume:
            args += ["--resume", resume]
    return Pipe(args, cwd, env)


def probe(provider, cwd, prompts, expected, resume=None):
    pipe = launch(provider, cwd, resume)
    end = time.monotonic() + 110
    seen = set()
    content = []
    counter = 0

    def receive():
        while time.monotonic() < end:
            m = pipe.read()
            if not m:
                continue
            method = m.get("method") or m.get("type") or "reply"
            if method == "session/update":
                update = m["params"]["update"]
                method = update["sessionUpdate"]
                if method == "agent_message_chunk":
                    content.append(update["content"].get("text", ""))
            if method == "item/agentMessage/delta":
                content.append(m["params"]["delta"])
            if method not in seen:
                print(provider, method, m.get("subtype", ""), flush=True)
                seen.add(method)
            if "error" in m and isinstance(m["error"], dict):
                print("rpc error", m["error"].get("code"))
                raise RuntimeError("provider rejected request")
            if "method" in m and "id" in m:
                pipe.send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "unsupported"}})
                continue
            if method == "control_request":
                pipe.send(
                    {
                        "type": "control_response",
                        "response": {"subtype": "error", "request_id": m["request_id"], "error": "disabled"},
                    }
                )
                continue
            return m
        raise TimeoutError

    def call(method, **params):
        nonlocal counter
        counter += 1
        pipe.send({"jsonrpc": "2.0", "method": method, "params": params, "id": counter})
        while True:
            m = receive()
            if m.get("id") == counter:
                return m["result"]

    try:
        if provider == "codex":
            call("initialize", clientInfo={"name": "termgrid_probe", "version": "0.1"})
            pipe.send({"method": "initialized"})
            if (call("account/read").get("account") or {}).get("type") != "chatgpt":
                raise RuntimeError("ChatGPT auth unavailable")
            info = call(
                "thread/resume" if resume else "thread/start",
                cwd=cwd,
                sandbox="read-only",
                approvalPolicy="never",
                **({"threadId": resume} if resume else {}),
            )
            session = info["thread"]["id"]
        elif provider == "agy":
            caps = call("initialize", protocolVersion=1, clientCapabilities={})["agentCapabilities"]
            print("loadSession", caps.get("loadSession"), "MCP", list(caps.get("mcpCapabilities", {})))
            if resume and not caps.get("loadSession"):
                raise RuntimeError("no load support")
            info = call(
                "session/load" if resume else "session/new",
                cwd=cwd,
                mcpServers=[],
                **({"sessionId": resume} if resume else {}),
            )
            session = resume or info["sessionId"]
        else:
            session = resume
        for prompt in prompts:
            content.clear()
            if provider == "codex":
                turn = call("turn/start", threadId=session, input=[{"type": "text", "text": prompt}])["turn"]["id"]
                while True:
                    m = receive()
                    if m.get("method") == "turn/completed" and m["params"]["turn"]["id"] == turn:
                        print("status", m["params"]["turn"]["status"])
                        break
            elif provider == "agy":
                print(
                    "stop",
                    call("session/prompt", sessionId=session, prompt=[{"type": "text", "text": prompt}])["stopReason"],
                )
            else:
                pipe.send({"type": "user", "message": {"role": "user", "content": prompt}})
                while True:
                    m = receive()
                    if m.get("type") == "result":
                        session = m["session_id"]
                        content.append(m.get("result", ""))
                        print("error", m.get("is_error"))
                        break
            if "".join(content).strip() != expected or not session or (resume and resume != session):
                raise RuntimeError("unexpected response or changed session")
            print(provider, "matched", "resumed" if resume else "fresh", flush=True)
        return session
    finally:
        pipe.close()
        print(provider, "tree closed", pipe.process.returncode, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=["codex", "claude", "agy"])
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    marker = "T" + secrets.token_hex(5)
    first = f"Remember this marker for this conversation. Reply only with the marker {marker}. No tools."
    again = "Repeat only the original marker, no punctuation, no tools."
    with tempfile.TemporaryDirectory(prefix="tg212-", dir=Path.cwd().parent / "Temp") as folder:
        sid = probe(args.provider, folder, [first, again], marker)
        probe(args.provider, folder, [again], marker, sid)
