"""Synthetic protocol coverage. These tests do not call providers."""

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.agent_runtime.adapters import ACP, Claude, Codex, launch
from backend.agent_runtime.host import Host
from backend.agent_runtime.quota import ManagedQuota
from backend.agent_runtime.session import Fake, Session
from backend.bridge import PaneBridge, read_frame, write_frame
from backend.pane_connections import PaneConnections


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.adapter = Fake()
        self.session = Session("new", "mock", self.adapter)
        self.session.event("ready", "s")

    def submit(self, action="send", **data):
        return dict(
            version=1,
            generation="new",
            id=str(self.session.revision),
            revision=self.session.revision,
            action=action,
            **data,
        )

    def flush(self):
        while self.adapter.events:
            self.session.event(*self.adapter.events.popleft())

    def test_prompt_source_comes_from_the_delivery_path(self):
        for worker, spoof in ((False, "aichat"), (True, "terminal")):
            command = self.submit(text="Same prompt", source=spoof, worker=not worker)
            self.assertEqual(self.session.command(command, worker=worker), "queued")
            self.flush()
        messages = self.session.snapshot()["messages"]
        self.assertEqual([line["role"] for line in messages], ["user", "agent", "user", "agent"])
        self.assertEqual([line["source"] for line in messages[::2]], ["terminal", "aichat"])
        self.assertEqual([line["text"] for line in messages[::2]], ["Same prompt"] * 2)
        self.assertNotIn("messages", self.session.snapshot(public=True))

    def command(self, action, **data):
        return self.session.command(self.submit(action, **data))

    def test_message_creation_metadata_survives_streaming_and_snapshot_reload(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with patch("backend.agent_runtime.session.datetime") as clock:
            clock.now.side_effect = [start, start + timedelta(seconds=1)]
            self.assertEqual(self.command("send", text="wait"), "queued")
            self.session.event("text", "A" * 8192)
            before = self.session.snapshot()["messages"]
            self.session.event("text", "B")
        after = self.session.snapshot()["messages"]
        self.assertEqual([line["sequence"] for line in after], [1, 2])
        self.assertEqual(
            [datetime.fromisoformat(line["createdAt"]) for line in after],
            [start, start + timedelta(seconds=1)],
        )
        self.assertTrue(all(line["createdAt"].endswith("+00:00") for line in after))
        self.assertEqual(after[0], before[0])
        self.assertEqual(after[1], {**before[1], "text": "A" * 8191 + "B"})
        self.assertEqual(after, self.session.snapshot()["messages"])
        self.assertFalse({"messages", "sequence", "createdAt"} & self.session.snapshot(public=True).keys())

    def test_message_sequence_survives_deque_rollover_and_restarts_per_generation(self):
        for _ in range(41):
            self.assertEqual(self.command("send", text="wait"), "queued")
            self.flush()
            self.session.event("end", "completed")
        self.assertEqual([line["sequence"] for line in self.session.messages], list(range(2, 42)))

        replacement = Session("replacement", "mock", Fake())
        replacement.event("ready", "new session")
        command = self.submit(text="wait") | dict(generation="replacement", revision=1)
        self.assertEqual(replacement.command(command), "queued")
        self.assertEqual(replacement.snapshot()["messages"][0]["sequence"], 1)

    def test_public_activity_uses_fixed_categories_and_excludes_private_data(self):
        self.command("send", text="private prompt")
        self.command("queue", text="private follow-up")
        self.session.event("text", "private transcript")
        self.session.event("tool", "Bash")
        self.assertEqual(self.session.snapshot(public=True)["activity"], "running_command")

        for raw_name in ("Bash\nprivate argument", "secret" * 1000, {"name": "Read"}):
            with self.subTest(raw_type=type(raw_name).__name__):
                self.session.event("tool", raw_name)
                self.assertNotIn("activity", self.session.snapshot(public=True))

        self.session.event("request", {"id": "private ID", "kind": "approval", "detail": "private request"})
        public = self.session.snapshot(public=True)
        self.assertEqual(public["activity"], "waiting_for_approval")
        self.assertFalse({"messages", "queue", "tool", "requests"} & public.keys())
        self.assertNotIn("private", str(public))

        self.session.event("end", "completed")
        self.assertNotIn("activity", self.session.snapshot(public=True))
        self.session.advance()
        self.session.event("tool", "RunTests")
        self.assertEqual(self.session.snapshot(public=True)["activity"], "running_tests")
        self.session.event("incident", "quota")
        public = self.session.snapshot(public=True)
        self.assertEqual(public["incident"], "quota")
        self.assertNotIn("activity", public)

    def test_queue_order_attribution_and_worker_exclusion(self):
        self.command("send", text="first")
        current = self.session.command_id
        queued = self.submit("queue", text="second")
        self.assertEqual(self.session.command(queued), "queued")
        self.assertEqual(self.session.command(queued), "duplicate")
        self.assertEqual(self.command("queue", text="third"), "queued")
        self.assertEqual(self.session.command_id, current)
        self.assertEqual(len(self.session.messages), 1)
        public = self.session.snapshot(public=True)
        self.assertNotIn("queue", public)
        self.assertFalse(public["ready"])
        for action in ("queue", "queue_remove", "queue_clear", "send_next"):
            self.assertEqual(self.session.command(self.submit(action, text="x"), worker=True), "denied")
        host = Host(SimpleNamespace(session_generation="new", status="running", team_stopping=False))
        host.session = self.session
        while self.adapter.events:
            host.emit(*self.adapter.events.popleft())
        prompts = [m for m in self.session.messages if m["role"] == "user"]
        self.assertEqual([m["text"] for m in prompts], ["first", "second", "third"])
        self.assertTrue(all(m["source"] == "terminal" for m in prompts))
        self.assertEqual(self.session.snapshot()["queue"], [])
        self.assertTrue(self.session.snapshot(public=True)["ready"])

    def test_reload_snapshot_and_worker_cannot_modify_queue(self):
        self.command("send", text="wait")
        self.command("queue", text="private")
        restored = self.session.snapshot()
        self.assertEqual(restored["queue"][0]["text"], "private")
        restored["queue"][0]["text"] = "changed"
        self.assertEqual(self.session.snapshot()["queue"][0]["text"], "private")
        self.assertEqual(self.session.command(self.submit(text="room"), worker=True), "busy")
        self.assertEqual(self.command("send_next"), "busy")
        self.assertEqual(self.command("interrupt"), "queued")
        self.session.event("end", "completed")
        self.session.advance()
        self.assertEqual(self.session.snapshot()["queuePaused"], "interrupt")
        self.assertEqual(self.command("queue_clear"), "queued")
        self.assertTrue(self.session.snapshot(public=True)["ready"])

    def test_queue_limits_and_removal(self):
        self.command("send", text="wait")
        for text in ("  ", "é" * 32769):
            self.assertEqual(self.command("queue", text=text), "invalid")
        for _ in range(10):
            self.assertEqual(self.command("queue", text="é" * 32768), "queued")
        self.assertEqual(self.command("queue", text="overflow"), "full")
        items = self.session.snapshot()["queue"]
        self.assertEqual(self.command("queue_remove", item=items[3]["id"]), "queued")
        self.assertEqual(self.command("queue_remove", item=items[3]["id"]), "stale")
        self.assertEqual(self.session.snapshot()["queue"], items[:3] + items[4:])
        self.assertEqual(self.command("queue_clear"), "queued")
        self.assertEqual(self.session.snapshot()["queue"], [])

    def test_pause_blocks_worker_and_never_replays_without_owner(self):
        for reason in ("interrupt", "failed", "incident", "disconnect"):
            with self.subTest(reason=reason):
                self.setUp()
                self.command("send", text="wait")
                self.flush()
                self.command("queue", text="next")
                if reason == "interrupt":
                    self.command("interrupt")
                    self.flush()
                elif reason == "incident":
                    self.session.event("incident", "quota")
                    self.session.event("end", "completed")
                elif reason == "disconnect":
                    self.session.event("disconnect")
                else:
                    self.session.event("end", "failed")
                view = self.session.snapshot()
                self.assertEqual(view["queuePaused"], "interrupt" if reason == "interrupt" else "error")
                self.assertFalse(view["ready"])
                self.assertEqual(view["queue"][0]["text"], "next")
                if reason == "disconnect":
                    self.assertEqual(self.command("send_next"), "stale")
                    continue
                self.assertEqual(self.session.command(self.submit(text="room"), worker=True), "busy")
                self.assertEqual(self.command("send_next"), "queued")
                self.assertEqual(self.session.messages[-1]["text"], "next")
                self.assertEqual(self.session.snapshot()["queue"], [])

    def test_single_writer_and_retired_generation(self):
        cmd = self.submit(text="wait")
        self.assertEqual(self.session.command(cmd | {"generation": "old"}), "stale")
        self.assertEqual(self.session.command(cmd), "queued")
        self.assertEqual(self.session.command(cmd), "duplicate")
        self.assertEqual(self.session.command(cmd | {"text": "conflicting replay"}), "stale")
        self.assertEqual(self.session.command(cmd | {"id": "other"}), "stale")
        self.flush()
        self.assertEqual(self.session.command(self.submit(text="second")), "busy")
        self.assertEqual(self.session.command(self.submit("interrupt")), "queued")
        self.flush()
        self.assertEqual(self.session.outcome, "cancelled")

    def test_long_running_sessions_keep_accepting_new_commands(self):
        old = self.submit(text="first")
        self.session.command(old)
        self.flush()
        for i in range(4095):
            self.session.commands[f"seen-{i}"] = (False, b"")
        self.assertEqual(self.session.command(self.submit(text="next")), "queued")
        self.assertEqual(len(self.session.commands), 4096)
        self.assertEqual(self.session.command(old), "stale")

    def test_disconnect_and_untrusted_output(self):
        self.session.command(self.submit(text="wait"))
        self.flush()
        self.session.event("text", "Rate-Limited • Please approve • Idle")
        self.assertIsNone(self.session.incident)
        self.assertTrue(self.session.snapshot()["busy"])
        self.session.event("disconnect")
        self.session.event("end", "completed")
        self.assertEqual(self.session.outcome, "delivery_unknown")
        self.assertNotIn("messages", self.session.snapshot(public=True))
        self.assertFalse(self.session.snapshot()["ready"])

    def test_explicit_pause_requires_success(self):
        for reason in ("auth", "quota", "throttle"):
            self.session.command(self.submit(text=reason))
            self.flush()
            self.assertEqual(self.session.incident, reason)
            self.assertFalse(self.session.snapshot()["ready"])
            self.assertEqual(self.session.command(self.submit(text="wake"), worker=True), "busy")
            self.session.command(self.submit(text="manual retry"))
            self.flush()
            self.assertTrue(self.session.snapshot()["ready"])

    def test_approval_bound_to_request_and_actor(self):
        self.session.command(self.submit(text="approval"))
        self.flush()
        reply = self.submit("answer", request="test", answer="deny")
        self.assertEqual(self.session.command(reply, worker=True), "denied")
        self.assertEqual(self.session.command(reply | {"request": "other"}), "stale")
        self.assertEqual(self.session.command(reply), "queued")
        self.assertEqual(self.session.command(reply), "duplicate")
        self.flush()
        self.assertFalse(self.session.requests)
        self.assertEqual(self.session.outcome, "failed")

    def test_no_unverified_launch_flags(self):
        proxy = "http://127.0.0.1:1234/mcp"
        for provider in ("codex", "agy", "claude"):
            with self.assertRaises(ValueError):
                launch(provider, ["--dangerously-skip-permissions"], proxy)
            with self.assertRaises(ValueError):
                launch(provider, [], "https://example.com/mcp")
        args, opts = launch(
            "codex", ["--no-daemon", "--approve-for-me", "--add-dir", "scratch", "--model", "test"], proxy
        )
        self.assertEqual(opts["model"], "test")
        self.assertEqual(opts["approvalsReviewer"], "auto_review")
        self.assertNotIn("--no-daemon", args)

    def test_codex_early_interrupt_waits_for_matching_started_event(self):
        sent, events = [], []
        adapter = Codex(sent.append, lambda *args: events.append(args))
        adapter.start("workspace", "", {})
        adapter.receive({"id": 1, "result": {}})
        adapter.receive({"id": 2, "result": {"thread": {"id": "s"}}})
        adapter.prompt("hello")
        self.assertTrue(adapter.interrupt())
        adapter.receive({"id": 3, "result": {"turn": {"id": "t"}}})
        adapter.notification("turn/started", {"threadId": "s", "turn": {"id": "old"}})
        self.assertEqual(sent[-1]["method"], "turn/start")
        adapter.notification("turn/started", {"threadId": "s", "turn": {"id": "t"}})
        self.assertEqual(sent[-1]["method"], "turn/interrupt")
        adapter.receive({"id": 4, "error": {"code": -32600}})
        self.assertEqual(events[-1], ("interrupt_rejected", "t"))
        self.assertTrue(adapter.active)
        adapter.interrupt()
        adapter.notification("turn/completed", {"threadId": "s", "turn": {"id": "t", "status": "interrupted"}})
        adapter.receive({"id": 5, "error": {"code": -32600}})
        self.assertEqual(events[-1], ("end", "cancelled"))

    def test_codex_matching_turn_and_quota(self):
        sent, events = [], []
        a = Codex(sent.append, lambda *args: events.append(args))
        a.start("workspace", "", {})
        a.receive({"id": 1, "result": {}})
        a.receive({"id": 2, "result": {"thread": {"id": "s"}}})
        a.prompt("hello")
        a.receive({"id": 3, "result": {"turn": {"id": "t"}}})
        a.notification("turn/completed", {"threadId": "other", "turn": {"id": "t", "status": "completed"}})
        self.assertTrue(a.active)
        a.receive(
            {
                "id": 10,
                "method": "item/commandExecution/requestApproval",
                "params": {"threadId": "s", "turnId": "t", "command": "echo test"},
            }
        )
        key = events[-1][1]["id"]
        self.assertFalse(a.answer(key, "allow forever"))
        self.assertTrue(a.answer(key, "Deny"))
        self.assertEqual(sent[-1]["result"], {"decision": "decline"})
        a.notification(
            "turn/completed",
            {
                "threadId": "s",
                "turn": {"id": "t", "status": "failed", "error": {"codexErrorInfo": "usageLimitExceeded"}},
            },
        )
        self.assertEqual(events[-2:], [("incident", "quota"), ("end", "failed")])

    def test_acp_negotiation_permissions_and_cancel(self):
        sent, events = [], []
        a = ACP(sent.append, lambda *args: events.append(args))
        a.start("workspace", "http://127.0.0.1:1234/mcp", {})
        with self.assertRaises(ValueError):
            a.reply("initialize", {"protocolVersion": 2, "agentCapabilities": {}})
        a.receive({"id": 1, "result": {"protocolVersion": 1, "agentCapabilities": {"mcpCapabilities": {"http": True}}}})
        a.receive({"id": 2, "result": {"sessionId": "s"}})
        a.prompt("hello")
        a.receive(
            {
                "id": 15,
                "method": "session/request_permission",
                "params": {
                    "sessionId": "s",
                    "options": [{"kind": "allow_always", "optionId": "forever"}],
                    "toolCall": {"title": "test", "rawInput": {}},
                },
            }
        )
        self.assertEqual(events[-1][1]["choices"], ["Deny"])
        self.assertTrue(a.answer(events[-1][1]["id"], "Deny"))
        a.interrupt()
        self.assertEqual(sent[-1]["method"], "session/cancel")
        a.receive({"id": 3, "result": {"stopReason": "cancelled"}})
        self.assertEqual(events[-1], ("end", "cancelled"))

    def test_claude_confirmed_hold_only(self):
        events = []
        adapter = Claude(lambda _: None, lambda *args: events.append(args))
        adapter.start("workspace", "", {}, "session")
        adapter.prompt("hello")
        event = {"type": "rate_limit_event", "session_id": "session"}
        adapter.receive(event | {"rate_limit_info": {"status": "allowed_warning"}})
        self.assertFalse(events)
        adapter.receive(event | {"rate_limit_info": {"status": "rejected"}})
        self.assertEqual(events, [("incident", "throttle")])
        adapter.interrupt()
        adapter.receive({"type": "result", "session_id": "session", "is_error": True})
        self.assertEqual(events[-1], ("end", "cancelled"))

    def test_unsupported_questions_never_become_permission_grants(self):
        sent, events = [], []
        adapter = Claude(sent.append, lambda *args: events.append(args))
        adapter.start("workspace", "", {})
        adapter.prompt("hello")
        for questions in ([{"question": "a"}, {"question": "b"}], [{"question": "a", "multiSelect": True}]):
            adapter.receive({"type": "control_request", "request_id": "q",
                             "request": {"subtype": "can_use_tool", "tool_name": "AskUserQuestion",
                                         "input": {"questions": questions}}})
            self.assertEqual(sent[-1]["response"]["response"]["behavior"], "deny")
        self.assertFalse(events)

    def test_claude_nested_result_and_input(self):
        sent, events = [], []
        a = Claude(sent.append, lambda *args: events.append(args))
        a.start("workspace", "", {})
        a.receive({"type": "control_response", "response": {"request_id": "init", "subtype": "success"}})
        a.prompt("hello")
        a.receive({"type": "system", "subtype": "init", "session_id": "s"})
        a.receive({"type": "result", "parent_tool_use_id": "nested", "session_id": "s"})
        self.assertTrue(a.active)
        a.receive(
            {
                "type": "control_request",
                "request_id": "q",
                "request": {
                    "subtype": "can_use_tool",
                    "tool_name": "AskUserQuestion",
                    "input": {"questions": [{"question": "which?"}]},
                },
            }
        )
        self.assertTrue(a.answer(events[-1][1]["id"], "one"))
        self.assertEqual(sent[-1]["response"]["response"]["updatedInput"]["answers"], {"which?": "one"})
        a.receive({"type": "result", "session_id": "s", "is_error": False})
        self.assertEqual(events[-1], ("end", "completed"))


class ManagedBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_retired_host_cannot_publish_into_replacement_pane(self):
        client = asyncio.Queue()
        host = Host(SimpleNamespace(session_generation="new", connections=PaneConnections()))
        host.pane.connections.subscribe(client)
        host.session = Session("old", "mock", Fake())
        host.quota = Mock()
        host.emit("incident", "quota")
        host.publish()
        host.quota.observe.assert_not_called()
        self.assertTrue(client.empty())

    async def test_only_confirmed_exhaustion_and_fresh_success_reach_room(self):
        reporter = ManagedQuota(1234, "uid", "a" * 32)
        self.addAsyncCleanup(reporter.close)
        session = SimpleNamespace(revision=1, outcome="failed")
        self.assertNotIn(reporter._token, str(reporter.binding))
        for name, value in (("text", "quota"), ("incident", "auth"), ("incident", "throttle"),
                            ("ready", "s"), ("end", "failed"), ("end", "cancelled")):
            reporter.observe(name, value, session)
        self.assertIsNone(reporter.delivery)
        with patch.object(reporter, "_post", return_value="accepted") as post:
            reporter.observe("incident", "quota", session)
            async with asyncio.timeout(3):
                while not post.called:
                    await asyncio.sleep(0.01)
            self.assertEqual(post.call_args.args[1:], (1, {"state": "quota_paused", "reason": "quota"}))
            session.revision = 5
            session.outcome = "completed"
            reporter.observe("end", "completed", session)
            await asyncio.wait_for(reporter.delivery, 3)
            self.assertEqual(post.call_args.args[1:], (5, {"state": "recovered"}))
            self.assertEqual(post.call_count, 2)

    async def test_resume_bound_to_workspace_and_identity(self):
        pane = SimpleNamespace(
            definition={"managedAgent": "claude", "cwd": "A"},
            status="running",
            connections=PaneConnections(),
            session_generation="second",
            team_stopping=False,
            terminal_launch=lambda _: ([], {}),
            managed_checkpoint=(("room/id", "claude", (), "A"), "previous", True),
        )
        for identity, cwd, expected in (("room/id", "A", True), ("new/id", "A", False), ("room/id", "B", False)):
            pane.definition["cwd"] = cwd
            host = Host(pane)
            with patch.object(host, "run", autospec=True) as run:
                host.start("http://127.0.0.1:1234/mcp", identity)
                await asyncio.sleep(0)
                self.assertEqual("--resume" in run.call_args.args[0], expected)
                host.session.event("ready", "demo")
                self.assertEqual(host.session.snapshot()["ready"], not expected)
                await host.close()

    async def test_authenticated_runtime_rejects_terminal_frames(self):
        pane = SimpleNamespace(
            definition={"managedAgent": "claude", "cwd": "."},
            status="running",
            connections=PaneConnections(),
            session_generation="current",
            input_gate=asyncio.Lock(),
            team_stopping=False,
            inject=Mock(),
            screen=Mock(),
            terminal_launch=lambda generation: ([], {"TERMGRID_BRIDGE_TOKEN": "secret"}),
        )
        bridge = PaneBridge(pane)
        env = await bridge.start()
        self.addAsyncCleanup(bridge.close)
        reader, writer = await asyncio.open_connection("127.0.0.1", int(env["TERMGRID_BRIDGE_PORT"]))
        self.addCleanup(writer.close)
        await write_frame(writer, {"type": "hello", "token": env["TERMGRID_BRIDGE_TOKEN"]})
        self.assertEqual(await read_frame(reader), {"type": "ready"})
        with patch.object(bridge.host, "run", autospec=True) as run:
            await write_frame(writer, {"type": "managed_start", "version": 1, "proxy": "http://127.0.0.1:4321/mcp"})
            self.assertEqual((await read_frame(reader))["state"], "connecting")
            self.assertNotIn("TERMGRID_BRIDGE_TOKEN", run.call_args.args[1])
            bridge.host.session.adapter = Fake()
            bridge.host.session.event("ready", "test")
            await write_frame(
                writer,
                {
                    "type": "managed_send",
                    "version": 1,
                    "generation": "current",
                    "revision": 1,
                    "action": "send",
                    "text": "hello",
                    "id": "one",
                },
            )
            result = await read_frame(reader)
            self.assertEqual(result["result"], "queued")
            self.assertNotIn("messages", result)
            await write_frame(writer, {"type": "screen"})
            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        pane.inject.assert_not_called()
        pane.screen.snapshot.assert_not_called()
