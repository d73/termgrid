"""One writer per generation. All mutations run on the owning event loop."""

import hashlib
import json
import secrets
import time
from collections import deque
from datetime import UTC, datetime

# Only fixed values cross the public boundary. Some providers supply tool names
# from plugins, so even a short name can contain private data.
_ACTIVITY_CATEGORIES = {
    "Bash": "running_command",
    "commandExecution": "running_command",
    "execute": "running_command",
    "Read": "reading_files",
    "read": "reading_files",
    "Edit": "editing_files",
    "Write": "editing_files",
    "fileChange": "editing_files",
    "edit": "editing_files",
    "Grep": "searching",
    "Glob": "searching",
    "search": "searching",
    "webSearch": "searching",
    "RunTests": "running_tests",
}


class Session:
    def __init__(self, generation, provider, adapter, *, verbosity="verbose"):
        self.verbosity = verbosity
        self.tool_lines = {}
        self.generation = generation
        self.provider = provider
        self.adapter = adapter
        self.revision = 0
        self.queue_revision = 0
        self.state = "connecting"
        self.changed = time.time()
        self.command_id = None
        self.turn = None
        self.session = None
        self.outcome = None
        self.incident = None
        self.requests = {}
        self.messages = deque(maxlen=40)
        self.rejected_steers = deque(maxlen=8)
        self.message_sequence = 0
        self.followups: list[dict[str, str]] = []
        self.paused: str | None = None
        self.commands = {}
        self.tool = None
        self.interrupting = False

    def change(self, *, streaming=False):
        self.revision += 1
        if not streaming:
            self.queue_revision = self.revision
        self.changed = time.time()

    def snapshot(self, *, public=False):
        result: dict[str, object] = dict(
            version=1,
            provider=self.provider,
            generation=self.generation,
            revision=self.revision,
            changed=self.changed,
            state=self.state,
            outcome=self.outcome,
            incident=self.incident,
            needsInput=bool(self.requests) and not self.interrupting,
            busy=self.state == "working",
            ready=self.state == "idle" and not self.incident and not self.followups,
            interrupting=self.interrupting,
        )
        if public:
            if self.state == "working" and not (self.incident or self.interrupting):
                if any(request.get("kind") == "approval" for request in self.requests.values()):
                    result["activity"] = "waiting_for_approval"
                elif (
                    not self.requests
                    and isinstance(self.tool, str)
                    and (activity := _ACTIVITY_CATEGORIES.get(self.tool))
                ):
                    result["activity"] = activity
        else:
            # Keep recent failures visible even if another burst of tool
            # output rolls the transcript before the host publishes it.
            first = self.messages[0]["sequence"] if self.messages else 0
            retained = [dict(line) for line in self.rejected_steers if line["sequence"] < first]
            retained.sort(key=lambda line: line["sequence"])
            result.update(
                messages=retained + [dict(line) for line in self.messages],
                queue=[dict(item) for item in self.followups],
                queuePaused=self.paused,
                requests=[] if self.interrupting else list(self.requests.values()),
                command=self.command_id,
                turn=self.turn,
                tool=self.tool,
                capabilities=self.adapter.capabilities,
            )
        return result

    def _pause(self, reason):
        if self.followups:
            self.paused = reason

    def _append_message(self, role, text, **fields):
        self.message_sequence += 1
        self.messages.append(dict(
            role=role,
            text=text,
            sequence=self.message_sequence,
            createdAt=datetime.now(UTC).isoformat(),
            **fields,
        ))

    def _activity(self, event):
        if self.verbosity == "minimal":
            return
        title, output = event.get("title"), event["output"]
        if self.verbosity == "verbose":
            if title or output:
                self._append_message("tool", "\n".join(filter(None, (title, output)))[-8192:])
            return

        # One expandable entry per ACP tool call, even with interleaved updates.
        key = event["id"]
        line = self.tool_lines.get(key)
        if line is None or line["sequence"] < self.messages[0]["sequence"]:
            self._append_message("tool", (title or "Tool")[:8192], output="")
            line = self.messages[-1]
            if key is not None:
                if self.messages.maxlen and len(self.tool_lines) >= self.messages.maxlen:
                    self.tool_lines.pop(next(iter(self.tool_lines)))
                self.tool_lines[key] = line
        elif title:
            line["text"] = title[:8192]
        if output and output != line["output"]:
            line["output"] = (line["output"] + output)[-8192:]
        if event["status"] in ("failed", "completed"):
            line["failed"] = event["status"] == "failed"
            self.tool_lines.pop(key, None)

    def _start(self, key, text, *, worker=False):
        self.tool_lines.clear()
        self.adapter.prompt(text)
        self.state = "working"
        self.outcome = "queued"
        self.command_id = key
        self.turn = None
        source = "aichat" if worker else "terminal"
        self._append_message("user", text[-8192:], source=source)

    def _next(self):
        item = self.followups[0]
        self._start(item["id"], item["text"], worker=item.get("source") == "aichat")
        self.followups.pop(0)
        self.paused = None

    def suspend(self, notice):
        self._append_message("user", notice, source="terminal")
        self.paused = "emergency"
        self.requests.clear()
        self.interrupting = False
        self.state = "connecting"
        self.outcome = "cancelled"
        self.tool = None
        self.change()

    def resume_queue(self):
        self.paused = None
        if self.followups:
            if self.incident:
                self._pause("error")
            else:
                self._next()
        self.change()

    def advance(self):
        """Called after the host records recovery for a completed turn."""
        if self.followups and self.state == "idle" and self.outcome == "completed" and not self.paused:
            self._next()
            self.change()

    def event(self, name, value=None):
        if self.state == "offline":
            return
        if name == "ready" and self.state == "connecting":
            self.session = value
            self.state = "idle"
        elif name == "disconnect":
            if self.state == "working":
                self.outcome = "delivery_unknown"
            self._pause("error")
            self.state = "offline"
            self.requests.clear()
            self.tool = None
        elif name == "incident" and value in ("quota", "auth", "throttle", "spend_limit"):
            self.incident = value
            self._pause("error")
        elif name == "recovered":
            self.incident = None
        elif name == "steer_rejected" and isinstance(value, tuple) and len(value) == 2:
            key, text = value
            for line in reversed(self.messages):
                if line.get("steer") == key:
                    line.update(rejected=True, text=text)
                    break
            else:
                self._append_message("user", text, source="terminal", steer=key, rejected=True)
                line = self.messages[-1]
            self.rejected_steers.append(line)
        elif self.state != "working":
            return
        elif name == "interrupt_rejected":
            self.interrupting = False
            self.outcome = "interrupt_rejected"
        elif name == "accepted":
            self.turn = value
            self.outcome = "accepted"
        elif name == "text":
            if not self.messages or self.messages[-1]["role"] != "agent":
                self._append_message("agent", "")
            self.messages[-1]["text"] = (self.messages[-1]["text"] + value)[-8192:]
        elif name == "activity" and isinstance(value, dict):
            self._activity(value)
        elif name == "tool":
            self.tool = value
        elif name == "request":
            if not isinstance(value, dict) or len(self.requests) >= 8:
                raise ValueError("pending request limit")
            self.requests[value["id"]] = value
        elif name == "withdraw":
            self.requests.pop(value, None)
        elif name == "end" and value in ("completed", "cancelled", "failed"):
            if self.interrupting or value == "cancelled":
                self._pause("interrupt")
            elif value == "failed":
                self._pause("error")
            self.state = "idle"
            self.outcome = value
            self.tool = None
            self.interrupting = False
            self.requests.clear()
            if value == "completed":
                self.incident = None
        else:
            return
        self.change(streaming=name in ("accepted", "text", "tool", "activity"))

    def chat_action(self, preference):
        if self.state == "idle":
            return "send" if not self.incident and not self.followups else None
        if self.state != "working":
            return None
        if preference == "steer" and "steer" in self.adapter.capabilities:
            return None if self.requests or self.interrupting or self.incident else "steer"
        return "queue" if len(self.followups) < 10 else None

    def command(self, data, *, worker=False, turn_action="queue"):
        if (
            not isinstance(data, dict)
            or type(data.get("version")) is not int
            or data["version"] != 1
            or type(data.get("revision")) is not int
            or data.get("generation") != self.generation
        ):
            return "stale"
        key = data.get("id")
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            return "invalid"
        # A receipt names one human message for one recipient. Retries may
        # have a newer snapshot or different injected rules.
        chat = worker and data.get("action") == "chat"
        digest = b"chat" if chat else hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
        if key in self.commands:
            return "duplicate" if self.commands[key] == (worker, digest) else "stale"
        action = data.get("action")
        # Chat addresses this session, not a particular turn. Resolve its
        # action now, even if the previous turn ended in transit.
        minimum = 0 if chat else (self.queue_revision if action == "queue" else self.revision)
        if not minimum <= data["revision"] <= self.revision or self.state in ("connecting", "offline"):
            return "stale"
        if chat:
            action = self.chat_action(turn_action)
            if not action:
                return "busy"
        elif worker and action != "send":
            return "denied"
        if action in ("send", "queue", "steer"):
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text.encode()) > 65536:
                return "invalid"
            if action == "steer":
                if self.state != "working" or self.requests or self.interrupting or self.incident:
                    return "busy"
                if "steer" not in self.adapter.capabilities:
                    return "unsupported"
                if not self.adapter.steer(key, text):
                    return "busy"
                self._append_message("user", text[-8192:], source="aichat" if worker else "terminal", steer=key)
            elif action == "queue":
                if self.state != "working":
                    return "busy"
                if len(self.followups) >= 10:
                    return "full"
                item = {"id": key, "text": text}
                if worker:
                    item["source"] = "aichat"
                self.followups.append(item)
                if self.interrupting:
                    self._pause("interrupt")
                elif self.incident:
                    self._pause("error")
            else:
                if self.state != "idle" or worker and (self.incident or self.followups):
                    return "busy"
                self._start(key, text, worker=worker)
        elif action == "queue_remove":
            remaining = [item for item in self.followups if item["id"] != data.get("item")]
            if len(remaining) == len(self.followups):
                return "stale"
            self.followups = remaining
            if not remaining:
                self.paused = None
        elif action == "queue_clear":
            self.followups.clear()
            self.paused = None
        elif action == "send_next":
            if self.state != "idle" or not self.followups or not self.paused:
                return "busy"
            self._next()
        elif action == "interrupt" and self.state == "working" and not self.interrupting:
            if not self.adapter.interrupt():
                return "unsupported"
            self.interrupting = True
            self._pause("interrupt")
        elif action == "answer" and not self.interrupting:
            req = data.get("request")
            answer = data.get("answer")
            if not isinstance(req, str) or req not in self.requests:
                return "stale"
            if not isinstance(answer, str) or not answer.strip() or len(answer) > 4096:
                return "invalid"
            if not self.adapter.answer(req, answer):
                return "invalid"
            del self.requests[req]
        else:
            return "unsupported"
        # Every accepted command advances the revision. Evicted packets remain stale.
        if len(self.commands) >= 4096:
            del self.commands[next(iter(self.commands))]
        self.commands[key] = (worker, digest)
        self.change()
        return "queued"


class Fake:
    """Deterministic conformance adapter. No provider calls or filesystem operations."""

    capabilities = ["prompt", "interrupt", "approval", "input"]

    def __init__(self):
        self.events = deque()

    def prompt(self, text):
        self.events.append(("accepted", secrets.token_hex(8)))
        if text in ("auth", "quota", "throttle"):
            self.events.extend([("incident", text), ("end", "failed")])
        elif text in ("approval", "input"):
            self.events.append(("request", {"id": "test", "kind": text, "detail": "Test request"}))
        elif text == "crash":
            self.events.append(("disconnect", None))
        elif text != "wait":
            self.events.extend([("text", "Test response"), ("end", "completed")])

    def interrupt(self):
        self.events.append(("end", "cancelled"))
        return True

    def answer(self, request, answer):
        self.events.append(("end", "completed" if answer != "deny" else "failed"))
        return True
