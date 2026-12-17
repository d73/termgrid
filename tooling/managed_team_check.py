"""Temporary aiChat room with real registration, heartbeat, quota routes and Job store."""

import argparse
import asyncio
import http.client
import json
import secrets
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import uvicorn
from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP

from backend.agent_runtime.quota import ManagedQuota
from tooling.managed_smoke import exercise

sys.path.append(str(Path.cwd().parent / "aiChat"))
from aichat.jobs.jobs import JobStore
from aichat.server.app import Application
from aichat.server.quota_reports import QuotaProducers
from aichat.server.registry import RuntimeRegistry
from aichat.server.web_routes import quota_pause
from aichat.wrappers.mcp_proxy import McpIdentityProxy


class Room:
    def __init__(self, root, port):
        self.port = port
        self.clock = time.time()
        self.room = room = Application()
        room.broadcast_status = AsyncMock()
        room.session_engine = None
        room.registry = registry = RuntimeRegistry(root)
        registry.seed({p: {} for p in ("codex", "claude", "agy")})
        self.team = {p: registry.register(p, requested_name="test-" + p) for p in ("codex", "claude", "agy")}

        def current(name, uid, epoch):
            row = registry.get_instance(name)
            return row and (row["identity_id"], row["epoch"]) == (uid, epoch)

        self.producers = room.app.state.quota_producers = QuotaProducers(
            root,
            current_registration=current,
            isolated=lambda *_: False,
            clock=lambda: self.clock,
            initialize_registry=registry.initialize_quota_fences,
        )
        self.jobs = JobStore(str(root / "jobs.json"))
        candidate = self.team["claude"]
        self.jobs.configure_quota_handoffs(
            self.producers,
            grace=lambda: 1,
            clock=lambda: self.clock,
            select=lambda *_: {k: candidate[k] for k in ("identity_id", "name")},
            accept_recipient=lambda *_: True,
            fallback=lambda *_: None,
        )
        self.api = FastAPI()
        self.api.include_router(room.identity_router)

        async def changed():
            self.jobs.reconcile_quota_pauses(self.clock)

        self.api.include_router(quota_pause.build_router(lambda: self.producers, changed, lambda _: False))

    def bind(self, reporter, row):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(
                "POST",
                "/api/heartbeat/" + row["name"],
                json.dumps(dict(managed_status="Idle", quota_binding=reporter.binding)),
                {"Authorization": "Bearer " + row["token"], "Content-Type": "application/json"},
            )
            response = conn.getresponse()
            assert response.status == 200 and json.loads(response.read())["ok"]
            assert self.producers.recognizes(reporter._token)
        finally:
            conn.close()

    async def handoff(self):
        owner, leader, candidate = (self.team[p] for p in ("codex", "agy", "claude"))
        uid = owner["identity_id"]
        policy = dict(worker_subtype="builder", review_revision=None, lead=None, security=None, qa=None, excluded=[])
        job = self.jobs.assign(
            None,
            channel="general",
            assigned_by=leader["name"],
            assigned_by_identity_id=leader["identity_id"],
            assignee_identity_id=uid,
            assignee_name=owner["name"],
            instructions="Read the synthetic marker.",
            title="Check marker",
            spec=None,
            handoff_policy=policy,
            authorize_policy=lambda: True,
        )
        self.jobs.accept(job["id"], job["assignment"]["assignment_id"], assignee_identity_id=uid, channel="general")
        reporter = ManagedQuota(self.port, uid, secrets.token_hex(16))
        await asyncio.to_thread(self.bind, reporter, owner)
        try:
            reporter.observe("incident", "quota", SimpleNamespace(revision=1))
            async with asyncio.timeout(6):
                while not self.jobs.get(job["id"]).get("quota_pause_card"):
                    await asyncio.sleep(0.05)
            assert not self.jobs.get(job["id"]).get("quota_offer")
            self.clock += 60
            self.jobs.reconcile_quota_pauses(self.clock)
            offer = self.jobs.get(job["id"])["quota_offer"]
            transferred = self.jobs.accept(
                job["id"], offer["assignment_id"], assignee_identity_id=candidate["identity_id"], channel="general"
            )
            assert transferred["assignee"] == candidate["name"]
            await asyncio.to_thread(self.bind, reporter, owner)
            reporter.observe("end", "completed", SimpleNamespace(revision=2, outcome="completed"))
            await asyncio.wait_for(asyncio.shield(reporter.delivery), 6)
            assert not self.producers.pause(uid)
            assert self.jobs.get(job["id"])["assignee"] == candidate["name"]
            print("PASS synthetic quota, grace, offer, acceptance, recovery", flush=True)
        finally:
            await reporter.close()
        self.clock += 31

    async def live(self, root, mcp_port, stub):
        for provider, row in self.team.items():
            proxy = McpIdentityProxy(f"http://127.0.0.1:{mcp_port}", "/mcp", row["name"], row["token"])
            proxy.start()
            try:
                cwd = root / provider
                cwd.mkdir()
                stub.server_port = proxy.port
                stub.called = False
                uid = row["identity_id"]
                stub.identity = f"{self.port}/{uid}"
                stub.bind = lambda reporter, row=row: self.bind(reporter, row)

                def verify(generation, uid=uid):
                    report = self.producers._bindings[uid]["report"]
                    assert report["state"] == "recovered" and report["session"] == generation

                stub.verify = verify
                await exercise(provider, str(cwd), stub)
            finally:
                proxy.stop()


def main(live):
    with (
        tempfile.TemporaryDirectory(prefix="tg-team-", dir=Path.cwd().parent / "Temp") as folder,
        socket.socket() as web,
        socket.socket() as tools,
    ):
        web.bind(("127.0.0.1", 0))
        tools.bind(("127.0.0.1", 0))
        root = Path(folder)
        room = Room(root, web.getsockname()[1])
        port = tools.getsockname()[1]
        stub = SimpleNamespace(marker=secrets.token_hex(8))
        mcp = FastMCP("aichat", host="127.0.0.1", port=port, stateless_http=True, json_response=True)

        @mcp.tool()
        def probe_marker() -> str:
            """Return the synthetic room marker."""
            stub.called = True
            return stub.marker

        servers = []
        try:
            for app, listener in [(room.api, web), (mcp.streamable_http_app(), tools)]:
                server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
                thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
                servers.append((server, thread))
                thread.start()
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                assert server.started
            asyncio.run(room.handoff())
            if live:
                asyncio.run(room.live(root, port, stub))
        finally:
            for server, thread in servers:
                server.should_exit = True
                thread.join(5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    main(parser.parse_args().live)
