"""Synthetic protocol coverage. These tests do not call providers."""

import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.agent_runtime.adapters import ACP, launch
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
        start = datetime(2026, 1, 1, tzinfo=UTC)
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
        self.assertEqual(opts["mode"], "agent")
        self.assertEqual(opts["additionalDirectories"], ["scratch"])
        self.assertNotIn("--no-daemon", args)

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

    def connect(self, provider, steering=True):
        self.sent = []
        a = ACP(self.sent.append, lambda *args: self.session.event(*args), provider)
        self.session = Session("new", provider, a)
        proxy = "http://127.0.0.1:1234/mcp"
        a.start("workspace", proxy, {}, "old")
        caps = {"mcpCapabilities": {"http": True}, "loadSession": True}
        a.receive({"id": 1, "result": {"protocolVersion": 1, "agentCapabilities": caps,
                                       "_meta": {"steering": {"supported": steering}}}})
        self.assertEqual(self.sent[-1]["method"], "session/load")
        self.assertEqual(self.sent[-1]["params"]["mcpServers"][0]["url"], proxy)
        a.receive({"id": 2, "result": {}})
        self.assertEqual(self.session.command(self.submit(text="start")), "queued")
        return a

    def test_chat_arriving_after_completion_and_retry(self):
        adapter = self.connect("codex")
        data = self.submit("chat", text="arriving")
        adapter.receive({"id": 3, "result": {"stopReason": "end_turn"}})
        self.assertEqual(self.session.command(data, worker=True, turn_action="steer"), "queued")
        self.assertEqual(self.sent[-1]["method"], "session/prompt")
        retry = dict(data, revision=self.session.revision)
        self.assertEqual(self.session.command(retry, worker=True), "duplicate")
        self.assertFalse(self.session.followups)
        self.session.followups = [{"id": str(i), "text": "full"} for i in range(10)]
        self.assertIsNone(self.session.chat_action("queue"))
        self.assertEqual(self.session.chat_action("steer"), "steer")
        self.session.interrupting = True
        self.assertIsNone(self.session.chat_action("steer"))

    def test_worker_chat_follows_owner_preference(self):
        self.connect("codex")
        change = self.submit("chat", text="change")
        self.session.change(streaming=True)
        self.assertEqual(self.session.command(change, worker=True, turn_action="steer"), "queued")
        self.assertEqual(self.sent[-1]["method"], "_session/steering")
        self.assertEqual(self.session.messages[-1]["source"], "aichat")
        self.assertEqual(self.session.command(self.submit("steer", text="x"), worker=True), "denied")

        for steering, preference in ((False, "steer"), (True, "queue")):
            adapter = self.connect("codex", steering)
            data = self.submit("chat", text="next")
            self.assertEqual(self.session.command(data, worker=True, turn_action=preference), "queued")
            self.assertEqual(self.session.command(data, worker=True, turn_action=preference), "duplicate")
            self.assertEqual([item["text"] for item in self.session.followups], ["next"])
            adapter.receive({"id": 3, "result": {"stopReason": "end_turn"}})
            self.session.advance()
            self.assertEqual(self.session.messages[-1]["source"], "aichat")
            self.assertEqual(self.session.messages[-1]["text"], "next")

    def test_stream_launch_and_settings(self):
        proxy = "http://127.0.0.1:1234/mcp"
        for provider, command in (("codex", ["codex-acp"]), ("claude", ["claude-agent-acp"]), ("agy", ["agy", "acp"])):
            self.assertEqual(launch(provider, [], proxy, "stream"), (command, {}))
            with self.assertRaises(ValueError):
                launch(provider, [], proxy, "invalid")
        options = launch("codex", ["--config", 'model_reasoning_effort="medium"', "--model", "m"], proxy)[1]
        sent = []
        a = ACP(sent.append, self.session.event, "codex")
        a.start("workspace", proxy, options)
        a.reply("session/new", {"sessionId": "test"})
        self.assertEqual(sent[-1]["params"]["configId"], "model")
        a.reply("session/set_config_option", {})
        self.assertEqual(sent[-1]["params"]["configId"], "reasoning_effort")

    def test_acp_extension_steers_and_streams_without_replacing_turn(self):
        for provider in ("codex", "claude"):
            a = self.connect(provider)
            a.receive({"method": "session/update", "params": {"sessionId": "old", "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "progress"}}}})
            self.assertEqual(self.session.messages[-1]["text"], "progress")
            self.assertEqual(self.session.command(self.submit("steer", text="change")), "queued")
            self.assertEqual(self.sent[-1]["method"], "_session/steering")
            self.assertEqual(self.sent[-1]["params"]["_meta"]["steering"]["idleBehavior"], "promptRequired")
            a.receive({"id": 4, "result": {"outcome": "injected"}})
            self.assertEqual(a.turn, 3)
            self.assertFalse(self.session.followups)
            a.receive({"id": 3, "result": {"stopReason": "end_turn"}})
            self.assertEqual(self.session.state, "idle")

    def test_verbosity_filters_only_tool_display(self):
        for level in ("minimal", "concise", "verbose"):
            session = Session("new", "mock", Fake(), verbosity=level)
            session.event("ready", "s")
            session.command(self.submit(text="test"))
            session.event("text", "progress")
            for key in ("a", "b"):
                session.event("activity", dict(id=key, title=key, output="", status="in_progress"))
            session.event("activity", dict(id="a", output="result", status="completed"))
            session.event("activity", dict(id="b", output="error", status="failed"))
            lines = session.snapshot()["messages"]
            self.assertEqual(lines[1]["text"], "progress")
            self.assertNotIn("messages", session.snapshot(public=True))
            if level == "minimal":
                self.assertEqual(len(lines), 2)
            elif level == "concise":
                self.assertEqual([(x["text"], x["output"], x["failed"]) for x in lines[2:]],
                                 [("a", "result", False), ("b", "error", True)])
            else:
                self.assertEqual([x["text"] for x in lines[2:]], ["a", "b", "result", "error"])

    def test_tool_display_is_private_and_generic_limit_is_not_quota(self):
        a = self.connect("claude")

        def update(**data):
            a.receive({"method": "session/update", "params": {"sessionId": "old", "update": data}})

        update(sessionUpdate="tool_call", kind="execute", toolCallId="t", title="example", rawInput="secret")
        update(sessionUpdate="tool_call_update", toolCallId="t",
               content=[{"type": "content", "content": {"type": "text", "text": "example output"}}])
        self.assertEqual(self.session.messages[-1]["text"], "example output")
        self.assertEqual([line["sequence"] for line in self.session.messages], [1, 2, 3])
        self.assertEqual(datetime.fromisoformat(self.session.messages[-1]["createdAt"]).utcoffset(), timedelta(0))
        self.assertNotIn("secret", str(self.session.messages))
        self.assertNotIn("example", str(self.session.snapshot(public=True)))
        self.assertEqual(self.session.snapshot(public=True)["activity"], "running_command")
        update(sessionUpdate="tool_call_update", toolCallId="t", status="completed")
        self.assertIsNone(self.session.tool)
        failure = {"severity": "error", "category": "limit"}
        update(sessionUpdate="session_info_update", _meta={"jetbrains": {"air": {"sessionFailure": failure}}})
        self.assertEqual(self.session.incident, "throttle")
        a.receive({"id": 3, "result": {"stopReason": "end_turn"}})
        self.assertEqual(self.session.outcome, "failed")

    def test_agy_overlap_both_reply_orders(self):
        for first in (3, 4):
            a = self.connect("agy", False)
            self.assertEqual(self.session.command(self.submit("steer", text="change")), "queued")
            self.assertEqual(self.sent[-1]["method"], "session/prompt")
            self.assertEqual(self.sent[-1]["params"]["sessionId"], "old")
            a.receive({"id": first, "result": {"stopReason": "end_turn"}})
            self.assertEqual(self.session.state, "working")
            a.receive({"id": 7 - first, "result": {"stopReason": "end_turn"}})
            self.assertEqual(self.session.state, "idle")

    def test_rejected_steer_preserves_primary_completion_and_queue(self):
        primary = {"id": 3, "result": {"stopReason": "end_turn"}}
        malformed = product(("agy", "codex", "claude"), (None, [], 0, {}))
        for provider, result in [*malformed, ("agy", {"stopReason": "cancelled"})]:
            steer = {"id": 4, "result": result}
            for replies in ((primary, steer), (steer, primary)):
                with self.subTest(provider=provider, result=result, first=replies[0]["id"]):
                    adapter = self.connect(provider)
                    adapter.emit = Mock(wraps=self.session.event)
                    self.assertEqual(self.session.command(self.submit("steer", text="change")), "queued")
                    method = "session/prompt" if provider == "agy" else "_session/steering"
                    self.assertEqual(self.sent[-1]["method"], method)
                    self.assertEqual(self.session.command(self.submit("queue", text="next")), "queued")
                    for reply in replies:
                        adapter.receive(reply)
                    adapter.receive(steer)
                    events = [call.args for call in adapter.emit.call_args_list]
                    self.assertCountEqual([event[0] for event in events], ["steer_rejected", "end"])
                    self.assertIn(("end", "completed"), events)
                    self.assertEqual(self.session.state, "idle")
                    line = self.session.messages[-1]
                    self.assertTrue(line["rejected"])
                    self.assertEqual(line["sequence"], 2)
                    self.assertEqual(datetime.fromisoformat(line["createdAt"]).utcoffset(), timedelta(0))
                    sent_count = len(self.sent)
                    self.session.advance()
                    self.session.advance()
                    self.assertEqual(len(self.sent), sent_count + 1)
                    self.assertEqual(self.sent[-1]["params"]["prompt"][0]["text"], "next")
                    self.assertEqual(self.session.state, "working")

    def test_agy_lost_steer_reply_does_not_replay_after_disconnect(self):
        adapter = self.connect("agy", False)
        disconnected = self.session
        adapter.emit = disconnected.event
        self.assertEqual(disconnected.command(self.submit("steer", text="change")), "queued")
        adapter.receive({"id": 3, "result": {"stopReason": "end_turn"}})
        self.assertEqual(disconnected.state, "working")
        disconnected.event("disconnect")
        self.assertEqual(disconnected.outcome, "delivery_unknown")
        old_sent = len(self.sent)
        adapter.receive({"id": 4, "result": {"stopReason": "end_turn"}})
        self.assertEqual(disconnected.outcome, "delivery_unknown")
        self.assertEqual(len(self.sent), old_sent)

        replacement = self.connect("agy", False)
        replacement.emit = Mock(wraps=self.session.event)
        replacement.receive({"id": 3, "result": {"stopReason": "end_turn"}})
        replacement.emit.assert_called_once_with("end", "completed")
        self.assertEqual(self.session.outcome, "completed")
        prompts = [request for request in self.sent if request["method"] == "session/prompt"]
        self.assertEqual([request["params"]["prompt"][0]["text"] for request in prompts], ["start"])

    def test_queue_tolerates_streaming_only_within_same_control_state(self):
        adapter = self.connect("codex")
        pending = self.submit("queue", text="next")
        adapter.notification("session/update", {"sessionId": "old", "update": {
            "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "progress"}}})
        self.session.event("tool", "Read")
        self.assertEqual(self.session.command(pending | {"action": "interrupt"}), "stale")
        self.assertEqual(self.session.command(pending | {"revision": self.session.revision + 1}), "stale")
        self.assertEqual(self.session.command(pending), "queued")
        self.assertEqual(self.session.command(pending), "duplicate")
        self.assertEqual(self.session.command(pending | {"id": "different"}), "stale")
        late = self.submit("queue", text="wrong turn")
        adapter.receive({"id": 3, "result": {"stopReason": "end_turn"}})
        self.session.advance()
        self.assertEqual(self.session.command(late), "stale")
        self.assertFalse(self.session.followups)

    def test_delayed_rejection_survives_transcript_rollover_without_replay(self):
        adapter = self.connect("codex")
        draft = "preserve this prefix" + "x" * 8192
        self.assertEqual(self.session.command(self.submit("steer", text=draft)), "queued")
        for batch in range(2):
            for i in range(40):
                adapter.notification("session/update", {"sessionId": "old", "update": {
                    "sessionUpdate": "tool_call", "toolCallId": str(i), "title": "Read"}})
            if batch == 0:
                adapter.receive({"id": 4, "result": {"outcome": "promptRequired"}})
            failures = [line for line in self.session.snapshot()["messages"] if line.get("rejected")]
            self.assertEqual([line["text"] for line in failures], [draft])
            self.assertNotIn("messages", self.session.snapshot(public=True))
        self.assertFalse(self.session.followups)
        self.assertEqual(len(self.sent), 4)

    def test_rejected_steer_does_not_fail_or_replay(self):
        a = self.connect("claude", False)
        self.assertEqual(self.session.command(self.submit("steer", text="change")), "unsupported")
        a = self.connect("codex")
        self.assertEqual(self.session.command(self.submit("steer", text="change")), "queued")
        a.receive({"id": 4, "result": {"outcome": "promptRequired"}})
        self.assertTrue(self.session.messages[-1]["rejected"])
        self.assertEqual(self.session.state, "working")
        self.assertFalse(self.session.followups)

    def test_steering_blocked_by_questions_permissions_and_interrupt(self):
        a = self.connect("agy")
        for method, params in (("elicitation/create", {"message": "name?", "requestedSchema": {
                "properties": {"name": {"type": "string"}}}}),
                ("session/request_permission", {"options": [], "toolCall": {"title": "Test"}})):
            a.receive({"method": method, "id": 100, "params": {"sessionId": "old", **params}})
            self.assertEqual(self.session.command(self.submit("steer", text="wait")), "busy")
            req = next(iter(self.session.requests))
            self.assertEqual(self.session.command(self.submit("answer", request=req, answer="Deny")), "queued")
        self.assertEqual(self.session.command(self.submit("interrupt")), "queued")
        self.assertEqual(self.session.command(self.submit("steer", text="wait")), "busy")

    def test_permission_offers_only_an_unambiguous_one_time_grant(self):
        adapter = self.connect("codex")
        once = {"kind": "allow_once", "optionId": "once"}
        always = {"kind": "allow_always", "optionId": "once"}
        malformed = [{"kind": "allow_once", "optionId": value} for value in (None, False, 0, "", [], {})]
        malformed.append({"kind": "allow_once"})
        denied = ["Deny"]
        for index, (options, choices) in enumerate((
            ([once, always], ["Deny"]),
            ([always, once], ["Deny"]),
            *(([option], denied) for option in malformed),
            ([once, {**always, "optionId": "permanent"}], ["Deny", "Allow once"]),
        )):
            with self.subTest(options=options):
                adapter.receive({
                    "method": "session/request_permission",
                    "id": 100 + index,
                    "params": {"sessionId": "old", "options": options,
                               "toolCall": {"title": "Fixture", "rawInput": {}}},
                })
                request = next(iter(self.session.requests.values()))
                self.assertEqual(request["choices"], choices)
                if choices == ["Deny"]:
                    self.assertFalse(adapter.answer(request["id"], "Allow once"))
                    self.assertEqual(self.session.command(
                        self.submit("answer", request=request["id"], answer="Deny")), "queued")
                    expected = {"outcome": "cancelled"}
                else:
                    self.assertEqual(self.session.command(
                        self.submit("answer", request=request["id"], answer="Allow once"), worker=True), "denied")
                    self.assertEqual(self.session.command(
                        self.submit("answer", request=request["id"], answer="Allow once")), "queued")
                    expected = {"outcome": "selected", "optionId": "once"}
                self.assertEqual(self.sent[-1]["result"], {"outcome": expected})
                self.assertFalse(adapter.answer(request["id"], "Allow once"))


class ManagedBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_and_node_launch_use_only_provider_environment(self):
        root = Path("C:/Adapter Fixture")
        node_entry = root / "npm/node_modules/@agentclientprotocol/claude-agent-acp/dist/index.js"
        workspace = "C:/Workspace With Spaces"
        environment = {
            "Path": str(root), "aPpDaTa": str(root), "SystemRoot": "C:/Windows",
            "oPeNaI_ApI_KeY": "synthetic-openai", "Anthropic_Api_Key": "synthetic-anthropic",
            "Gh_Token": "synthetic-unrelated", "NoDe_OpTiOnS": "synthetic-override",
            "NODE_PATH": "synthetic-search-path", "TeRmGrId_BrIdGe_ToKeN": "synthetic-wrapper",
        }

        def spawn_gated(spawn, _kill, bootstrap, arguments, **_kwargs):
            spawn([*bootstrap, *arguments])
            raise OSError("fixture ends before a child is started")

        for provider, adapter, credential, expected_args in (
            ("codex", root / "codex-acp.exe", "OPENAI_API_KEY", []),
            ("claude", root / "node.exe", "ANTHROPIC_API_KEY", [str(node_entry)]),
        ):
            with self.subTest(provider=provider):
                pane = SimpleNamespace(definition={"managedAgent": provider, "cwd": workspace}, status="running",
                                       session_generation="new", connections=PaneConnections(),
                                       terminal_launch=lambda _: ([], environment))
                host = Host(pane)
                files = {adapter, node_entry} if provider == "claude" else {adapter}
                with (patch.object(Path, "is_file", autospec=True, side_effect=files.__contains__),
                      patch("backend.winjob.spawn_gated", side_effect=spawn_gated),
                      patch("backend.agent_runtime.transport.subprocess.Popen") as popen,
                      self.assertLogs("backend.agent_runtime.host", level="WARNING") as logs):
                    host.start("http://127.0.0.1:1234/mcp")
                    await host.task
                expected_env = {
                    "PATH": str(root), "APPDATA": str(root), "SYSTEMROOT": "C:/Windows",
                    credential: environment[next(key for key in environment if key.upper() == credential)],
                }
                self.assertEqual(popen.call_args.kwargs["env"], expected_env)
                self.assertEqual(popen.call_args.kwargs["cwd"], workspace)
                self.assertFalse(popen.call_args.kwargs.get("shell", False))
                args = popen.call_args.args[0]
                self.assertEqual(args[args.index("--hidden") + 1:], [str(adapter), *expected_args])
                self.assertNotIn("synthetic-", str(logs.output))
                self.assertNotIn("synthetic-", str(host.wrapper_snapshot()))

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

    async def test_retry_recovery_before_new_pause(self):
        reporter = ManagedQuota(1234, "uid", "a" * 32)
        self.addAsyncCleanup(reporter.close)
        session = SimpleNamespace(revision=1, outcome="failed")
        calls = []
        done = asyncio.Event()

        async def deliver(post, token, seq, state):
            calls.append((seq, state["state"]))
            if len(calls) == 1:
                session.revision, session.outcome = 2, "completed"
                reporter.observe("end", "completed", session)
            elif len(calls) == 2:
                session.revision = 3
                reporter.observe("incident", "quota", session)
                return "retry"
            elif len(calls) == 3:
                return "duplicate"
            else:
                done.set()
            return "accepted"

        with patch("backend.agent_runtime.quota.asyncio.to_thread", deliver):
            reporter.observe("incident", "quota", session)
            await asyncio.wait_for(done.wait(), 1)
        self.assertEqual(calls, [(1, "quota_paused"), (2, "recovered"), (2, "recovered"), (3, "quota_paused")])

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
                self.assertEqual(host.resume, "previous" if expected else None)
                self.assertEqual(run.call_args.args[0], ["claude-agent-acp"])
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
