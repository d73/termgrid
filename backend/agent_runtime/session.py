"""One writer per generation. All mutations run on the owning event loop."""

import hashlib
import json
import secrets
import time
from collections import deque


class Session:
    def __init__(self, generation, provider, adapter):
        self.generation = generation
        self.provider = provider
        self.adapter = adapter
        self.revision = 0
        self.state = "connecting"
        self.changed = time.time()
        self.command_id = None
        self.turn = None
        self.session = None
        self.outcome = None
        self.incident = None
        self.requests = {}
        self.messages = deque(maxlen=40)
        self.commands = {}
        self.tool = None
        self.interrupting = False

    def change(self):
        self.revision += 1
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
            ready=self.state == "idle" and not self.incident,
            interrupting=self.interrupting,
        )
        if not public:
            result.update(
                messages=[dict(line) for line in self.messages],
                requests=[] if self.interrupting else list(self.requests.values()),
                command=self.command_id,
                turn=self.turn,
                tool=self.tool,
                capabilities=self.adapter.capabilities,
            )
        return result

    def event(self, name, value=None):
        if self.state == "offline":
            return
        if name == "ready" and self.state == "connecting":
            self.session = value
            self.state = "idle"
        elif name == "disconnect":
            if self.state == "working":
                self.outcome = "delivery_unknown"
            self.state = "offline"
            self.requests.clear()
            self.tool = None
        elif name == "incident" and value in ("quota", "auth", "throttle", "spend_limit"):
            self.incident = value
        elif name == "recovered":
            self.incident = None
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
                self.messages.append({"role": "agent", "text": ""})
            self.messages[-1]["text"] = (self.messages[-1]["text"] + value)[-8192:]
        elif name == "tool":
            self.tool = value
        elif name == "request":
            if not isinstance(value, dict) or len(self.requests) >= 8:
                raise ValueError("pending request limit")
            self.requests[value["id"]] = value
        elif name == "withdraw":
            self.requests.pop(value, None)
        elif name == "end" and value in ("completed", "cancelled", "failed"):
            self.state = "idle"
            self.outcome = value
            self.tool = None
            self.interrupting = False
            self.requests.clear()
            if value == "completed":
                self.incident = None
        else:
            return
        self.change()

    def command(self, data, *, worker=False):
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
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
        if key in self.commands:
            return "duplicate" if self.commands[key] == (worker, digest) else "stale"
        if data.get("revision") != self.revision or self.state in ("connecting", "offline"):
            return "stale"
        action = data.get("action")
        if worker and action != "send":
            return "denied"
        if action == "send":
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text.encode()) > 65536:
                return "invalid"
            if self.state != "idle" or self.incident and worker:
                return "busy"
            self.adapter.prompt(text)
            self.state = "working"
            self.outcome = "queued"
            self.command_id = key
            self.turn = None
            source = "aichat" if worker else "terminal"
            self.messages.append({"role": "user", "source": source, "text": text[-8192:]})
        elif action == "interrupt" and self.state == "working" and not self.interrupting:
            if not self.adapter.interrupt():
                return "unsupported"
            self.interrupting = True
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
