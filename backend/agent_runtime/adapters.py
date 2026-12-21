"""Protocol-specific translation. Never classify messages by their rendered text."""

import json
import re
import secrets
from collections import Counter


def launch(provider, args, proxy, mode="stream"):
    if not isinstance(proxy, str) or not re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}/[a-zA-Z0-9_/-]+", proxy):
        raise ValueError("invalid room proxy")
    opts = {}
    if mode != "stream":
        raise ValueError("managed agents require stream mode")
    argv = {"codex": ["codex-acp"], "claude": ["claude-agent-acp"], "agy": ["agy", "acp"]}[provider]
    args = iter(args)
    for flag in args:
        if provider == "codex" and flag == "--no-daemon":
            continue
        if provider == "codex" and flag == "--approve-for-me":
            opts["mode"] = "agent"  # Codex workspace-write with auto review
            continue
        value = next(args, "")
        if not value or value.startswith("-"):
            raise ValueError("invalid provider option")
        if flag == "--model":
            opts["model"] = value
        elif flag == "--add-dir":
            opts.setdefault("additionalDirectories", []).append(value)
        elif provider == "claude" and flag == "--effort" and value in ("low", "medium", "high", "max"):
            opts["effort"] = value
        elif provider == "codex" and flag == "--config" and (
            effort := re.fullmatch(r'model_reasoning_effort="(low|medium|high|xhigh)"', value)
        ):
            opts["reasoning_effort"] = effort[1]
        else:
            raise ValueError("unsupported managed option")
    return argv, opts


class ACP:
    def __init__(self, send, emit, provider="agy"):
        self.provider = provider
        self.send = send
        self.emit = emit
        self.pending = {}
        self.next_id = 0
        self.rpc = {}
        self.steers = {}
        self.setup = []
        self.session = None
        self.catalog_replies = []
        self.turn = None
        self.active = False
        self.capabilities = ["prompt", "interrupt", "approval"]

    def call(self, method, **params):
        if len(self.rpc) >= 16:
            raise ValueError("too many calls")
        self.next_id += 1
        self.rpc[self.next_id] = method
        self.send({"jsonrpc": "2.0", "method": method, "id": self.next_id, "params": params})
        return self.next_id

    def ask(self, message, detail, choices, kind="approval"):
        if not isinstance(detail, str) or len(detail) > 8192:
            raise ValueError("invalid request detail")
        key = secrets.token_hex(16)
        self.pending[key] = (message, choices)
        self.emit("request", {"id": key, "kind": kind, "detail": detail, "choices": list(choices)})

    def answer(self, key, answer):
        if key not in self.pending:
            return False
        msg, choices = self.pending[key]
        if choices and answer not in choices:
            return False
        if msg["method"] == "elicitation/create":
            field = next(iter(msg["params"]["requestedSchema"]["properties"]))
            self.respond(msg, {"action": "accept", "content": {field: answer}})
        else:
            self.respond(msg, choices[answer])
        del self.pending[key]
        return True

    def respond(self, msg, result):
        self.send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    def finish(self, status):
        self.active = False
        self.turn = None
        self.pending.clear()
        self.emit("end", status)

    def receive(self, msg):
        if "method" in msg:
            if "id" not in msg:
                self.notification(msg["method"], msg.get("params", {}))
            elif not self.active or not self.request(msg):
                self.send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}})
            return
        key = msg.get("id")
        method = self.rpc.pop(key, None)
        if not method:
            return
        if key in self.steers:
            command = self.steers.pop(key)
            result = msg.get("result")
            if ("error" in msg
                    or not isinstance(result, dict)
                    or (method == "_session/steering" and result.get("outcome") != "injected")
                    or (method == "session/prompt" and result.get("stopReason") != "end_turn")):
                self.emit("steer_rejected", command)
            if method == "session/prompt" and self.primary_end:
                self.complete_if_ready()
            return
        if "error" in msg:
            if msg["error"].get("code") == -32000:
                self.emit("incident", "auth")
            if method != "session/prompt":
                raise ValueError("provider rejected control request")
            self.primary_end = "failed"
            self.complete_if_ready()
        else:
            self.reply(method, msg["result"])

    def start(self, cwd, proxy, options, resume=None):
        self.cwd, self.proxy, self.options, self.resume = cwd, proxy, options, resume
        caps = {"elicitation": {"form": {}},
                "_meta": {"jetbrains": {"air": {"version": 1, "capabilities": ["sessionFailure"]}}}}
        self.call("initialize", protocolVersion=1, clientCapabilities=caps)

    def reply(self, method, result):
        if method == "initialize":
            caps = result["agentCapabilities"]
            if result["protocolVersion"] != 1 or not caps.get("mcpCapabilities", {}).get("http"):
                raise ValueError("ACP v1 with HTTP MCP required")
            self.catalog_replies.append(result)
            if caps.get("loadSession"):
                self.capabilities.append("resume")
            params = dict(
                cwd=self.cwd, mcpServers=[{"type": "http", "name": "aichat", "url": self.proxy, "headers": []}]
            )
            if self.provider == "agy" or result.get("_meta", {}).get("steering", {}).get("supported") is True:
                self.capabilities.append("steer")
            if "additionalDirectories" in self.options:
                params["additionalDirectories"] = self.options["additionalDirectories"]
            if self.resume:
                if "resume" not in self.capabilities:
                    raise ValueError("resume unsupported")
                self.call("session/load", sessionId=self.resume, **params)
            else:
                self.call("session/new", **params)
        elif method in ("session/new", "session/load"):
            self.session = self.resume or result["sessionId"]
            self.catalog_replies.append(result)
            # Changing the model can reset the available efforts.
            self.setup = [k for k in ("mode", "model", "effort", "reasoning_effort") if k in self.options]
            self.configure()
        elif method == "session/set_config_option":
            self.catalog_replies.append(result)
            self.configure()
        elif method == "session/prompt":
            self.primary_end = {"end_turn": "completed", "cancelled": "cancelled"}.get(result["stopReason"], "failed")
            self.complete_if_ready()

    def configure(self):
        if self.setup:
            key = self.setup.pop(0)
            self.call("session/set_config_option", sessionId=self.session, configId=key, value=self.options[key])
        else:
            self.emit("ready", self.session)

    def complete_if_ready(self):
        # Agy may resolve overlapping prompts in either order.
        if self.provider == "agy" and self.steers:
            return
        self.finish("failed" if self.failed else self.primary_end)

    def prompt(self, text):
        self.primary_end = None
        self.failed = False
        self.tools = {}
        self.turn = self.call("session/prompt", sessionId=self.session, prompt=[{"type": "text", "text": text}])
        self.active = True

    def steer(self, key, text):
        if not self.active or self.pending or self.primary_end or len(self.rpc) >= 15:
            return False
        params = dict(sessionId=self.session, prompt=[{"type": "text", "text": text}])
        if self.provider == "agy":
            rpc = self.call("session/prompt", **params)
        else:
            rpc = self.call("_session/steering", _meta={"steering": {"idleBehavior": "promptRequired"}}, **params)
        # Retain the original draft until the provider replies. The visible
        # transcript may have rolled over by the time it rejects the steer.
        self.steers[rpc] = (key, text)
        return True

    def interrupt(self):
        self.send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self.session}})
        return True

    def request(self, msg) -> bool:
        p = msg["params"]
        if p.get("sessionId") != self.session:
            return False
        if msg["method"] == "elicitation/create":
            props = p.get("requestedSchema", {}).get("properties", {})
            field = next(iter(props.values())) if len(props) == 1 else {}
            if p.get("mode", "form") != "form" or field.get("type") != "string" or "oneOf" in field:
                self.respond(msg, {"action": "decline"})
                return True
            detail = p["message"] + "\n" + field.get("description", field.get("title", ""))
            self.ask(msg, detail, {v: v for v in field.get("enum", [])}, "input")
            return True
        if msg["method"] != "session/request_permission":
            return False
        choices = {"Deny": {"outcome": {"outcome": "cancelled"}}}
        detail = json.dumps(p["toolCall"].get("rawInput"), ensure_ascii=False)
        options = p.get("options")
        valid_options = isinstance(options, list) and all(
            isinstance(option, dict) and isinstance(option.get("optionId"), str) and option["optionId"].strip()
            for option in options
        )
        if detail != "null" and len(detail) <= 4096 and valid_options:
            ids = Counter(option["optionId"] for option in options)
            one_time = [
                option["optionId"] for option in options
                if option.get("kind") == "allow_once" and ids[option["optionId"]] == 1
            ]
            if len(one_time) == 1:
                choices["Allow once"] = {"outcome": {"outcome": "selected", "optionId": one_time[0]}}
        self.ask(msg, p["toolCall"]["title"] + "\n" + detail[:4096], choices)
        return True

    def notification(self, method, p):
        if method == "$/cancel_request":
            for key, (msg, _) in list(self.pending.items()):
                if msg["id"] == p.get("requestId"):
                    del self.pending[key]
                    self.emit("withdraw", key)
            return
        if method != "session/update" or p.get("sessionId") != self.session:
            return
        u = p["update"]
        kind = u["sessionUpdate"]
        if kind == "config_option_update":
            self.catalog_replies.append(u)
            return
        if not self.active:
            return
        self.emit("accepted", self.turn)
        if kind == "session_info_update":
            failure = u.get("_meta", {}).get("jetbrains", {}).get("air", {}).get("sessionFailure") or {}
            incident = {"quota_exhausted": "quota", "rate_limited": "throttle", "auth_required": "auth"}.get(
                failure.get("reason", "")
            )
            if failure.get("severity") == "error":
                self.failed = True
                if incident:
                    self.emit("incident", incident)
                elif failure.get("category") == "limit":
                    # A generic limit may be transient. Never publish it as confirmed exhaustion.
                    self.emit("incident", "throttle")
        elif kind == "agent_message_chunk" and u["content"]["type"] == "text":
            self.emit("text", u["content"]["text"])
        elif kind in ("tool_call", "tool_call_update"):
            tool_id = u.get("toolCallId")
            if u.get("status") in ("completed", "failed"):
                self.tools.pop(tool_id, None)
            elif len(self.tools) < 64:
                self.tools[tool_id] = u.get("kind") or self.tools.get(tool_id, "tool")
            self.emit("tool", next(reversed(self.tools.values()), None))
            # Only display ACP presentation blocks. Raw payloads may contain credentials.
            parts = []
            for block in u.get("content") or []:
                if block.get("type") == "content" and block["content"].get("type") == "text":
                    parts.append(block["content"]["text"])
            self.emit("activity", {
                "id": tool_id, "title": u.get("title"), "status": u.get("status"),
                "output": "\n".join(parts)[-8192:],
            })
