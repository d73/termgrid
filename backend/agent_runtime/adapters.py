"""Protocol-specific translation. Never classify messages by their rendered text."""

import json
import re
import secrets


def launch(provider, args, proxy):
    if not isinstance(proxy, str) or not re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}/[a-zA-Z0-9_/-]+", proxy):
        raise ValueError("invalid room proxy")
    opts = {}
    argv = {
        "codex": ["codex", "app-server", "-c", f'mcp_servers.aichat.url="{proxy}"'],
        "agy": ["agy", "acp"],
        "claude": [
            "claude",
            "-p",
            "--verbose",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--permission-prompt-tool",
            "stdio",
            "--mcp-config",
            json.dumps({"mcpServers": {"aichat": {"type": "http", "url": proxy}}}),
        ],
    }[provider]
    args = iter(args)
    for flag in args:
        if provider == "codex" and flag == "--no-daemon":
            continue
        if provider == "codex" and flag == "--approve-for-me":
            opts.update(approvalsReviewer="auto_review", sandbox="workspace-write", approvalPolicy="on-request")
            continue
        value = next(args, "")
        if not value or value.startswith("-"):
            raise ValueError("invalid provider option")
        if flag == "--model" and provider != "claude":
            opts["model"] = value
        elif provider == "codex" and flag == "--add-dir":
            opts.setdefault("config", {}).setdefault("sandbox_workspace_write", {}).setdefault(
                "writable_roots", []
            ).append(value)
        elif (
            provider == "codex"
            and flag == "--config"
            and re.fullmatch(r'model_reasoning_effort="(low|medium|high|xhigh)"', value)
        ):
            argv.extend(["-c", value])
        elif flag == "--add-dir" or provider == "claude" and flag in ("--model", "--effort"):
            argv.extend([flag, value])
        else:
            raise ValueError("unsupported managed option")
    return argv, opts


class Adapter:
    def __init__(self, send, emit):
        self.send = send
        self.emit = emit
        self.pending = {}
        self.next_id = 0
        self.rpc = {}
        self.interrupts = {}
        self.session = None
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
        self.respond(msg, choices[answer] if choices else answer)
        del self.pending[key]
        return True

    def respond(self, msg, result):
        self.send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

    def finish(self, status):
        self.active = False
        self.turn = None
        self.pending.clear()
        self.emit("end", status)

    def request(self, msg) -> bool:
        return False

    def notification(self, method, p):
        raise NotImplementedError

    def reply(self, method, result):
        raise NotImplementedError

    def receive(self, msg):
        if "method" in msg:
            if "id" in msg:
                if self.active and self.request(msg):
                    return
                self.send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "Unsupported"}})
            else:
                self.notification(msg["method"], msg.get("params", {}))
        elif "id" in msg:
            method = self.rpc.pop(msg["id"], None)
            if not method:
                return
            if "error" in msg:
                if method == "turn/interrupt":
                    target = self.interrupts.pop(msg["id"], None)
                    if target and self.active and self.turn == target:
                        self.emit("interrupt_rejected", target)
                    return
                if msg["error"].get("code") == -32000 and isinstance(self, ACP):
                    self.emit("incident", "auth")
                if method in ("turn/start", "session/prompt"):
                    self.finish("failed")
                else:
                    raise ValueError("provider rejected control request")
            else:
                if method == "turn/interrupt":
                    self.interrupts.pop(msg["id"], None)
                    return
                self.reply(method, msg["result"])


class Codex(Adapter):
    def start(self, cwd, proxy, options, resume=None):
        self.cwd, self.options, self.resume = cwd, options, resume
        self.capabilities.extend(["input", "resume"])
        self.call("initialize", clientInfo={"name": "termgrid", "version": "1"})

    def reply(self, method, result):
        if method == "initialize":
            self.send({"method": "initialized"})
            if self.resume:
                self.call("thread/resume", threadId=self.resume, cwd=self.cwd, **self.options)
            else:
                self.call("thread/start", cwd=self.cwd, **self.options)
        elif method in ("thread/start", "thread/resume"):
            self.session = result["thread"]["id"]
            if self.resume and self.session != self.resume:
                raise ValueError("wrong thread")
            self.emit("ready", self.session)
        elif method == "turn/start":
            self.turn = result["turn"]["id"]
            self.emit("accepted", self.turn)
            self._flush_interrupt()

    def prompt(self, text):
        self.started = None
        self.stop_requested = False
        self.call("turn/start", threadId=self.session, input=[{"type": "text", "text": text}])
        self.active = True

    def interrupt(self):
        self.stop_requested = True
        self._flush_interrupt()
        return True

    def _flush_interrupt(self):
        # The start RPC may return before the server has an interruptible turn.
        if self.stop_requested and self.turn and self.started == self.turn:
            self.stop_requested = False
            rpc = self.call("turn/interrupt", threadId=self.session, turnId=self.turn)
            self.interrupts[rpc] = self.turn

    def request(self, msg) -> bool:
        p = msg["params"]
        if not self.turn or p.get("threadId") != self.session or p.get("turnId") != self.turn:
            return False
        method = msg["method"]
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            detail = p.get("command") if "commandExecution" in method else p.get("reason")
            if not detail or len(detail) > 4096 or "fileChange" in method:
                self.respond(msg, {"decision": "decline"})
            else:
                self.ask(msg, detail, {"Allow once": {"decision": "accept"}, "Deny": {"decision": "decline"}})
        elif method == "item/tool/requestUserInput" and len(p["questions"]) == 1:
            question = p["questions"][0]
            if question.get("isSecret"):
                return False
            self.ask(msg, question["question"], {}, "input")
        else:
            return False
        return True

    def respond(self, msg, result):
        if msg["method"] == "item/tool/requestUserInput":
            result = {"answers": {msg["params"]["questions"][0]["id"]: {"answers": [result]}}}
        super().respond(msg, result)

    def notification(self, method, p):
        if not self.active or p.get("threadId") != self.session:
            return
        if method == "turn/started":
            self.started = p["turn"]["id"]
            self._flush_interrupt()
        elif method == "turn/completed" and p["turn"]["id"] == self.turn:
            turn = p["turn"]
            code = (turn.get("error") or {}).get("codexErrorInfo")
            if code == "usageLimitExceeded":
                self.emit("incident", "quota")
            elif code == "unauthorized" or isinstance(code, dict) and "unauthorized" in code:
                self.emit("incident", "auth")
            self.finish({"completed": "completed", "interrupted": "cancelled"}.get(turn["status"], "failed"))
        elif method == "serverRequest/resolved":
            for key, (msg, _) in list(self.pending.items()):
                if msg["id"] == p["requestId"]:
                    del self.pending[key]
                    self.emit("withdraw", key)
        elif self.turn and p.get("turnId") == self.turn:
            if method == "item/agentMessage/delta":
                self.emit("text", p["delta"])
            elif method in ("item/started", "item/completed") and p["item"]["type"] in (
                "commandExecution",
                "fileChange",
                "mcpToolCall",
                "webSearch",
            ):
                self.emit("tool", p["item"]["type"] if method.endswith("started") else None)


class ACP(Adapter):
    def start(self, cwd, proxy, options, resume=None):
        self.cwd, self.proxy, self.options, self.resume = cwd, proxy, options, resume
        self.call("initialize", protocolVersion=1, clientCapabilities={})

    def reply(self, method, result):
        if method == "initialize":
            caps = result["agentCapabilities"]
            if result["protocolVersion"] != 1 or not caps.get("mcpCapabilities", {}).get("http"):
                raise ValueError("ACP v1 with HTTP MCP required")
            if caps.get("loadSession"):
                self.capabilities.append("resume")
            params = dict(
                cwd=self.cwd, mcpServers=[{"type": "http", "name": "aichat", "url": self.proxy, "headers": []}]
            )
            if self.resume:
                if "resume" not in self.capabilities:
                    raise ValueError("resume unsupported")
                self.call("session/load", sessionId=self.resume, **params)
            else:
                self.call("session/new", **params)
        elif method in ("session/new", "session/load"):
            self.session = self.resume or result["sessionId"]
            if "model" in self.options:
                self.call("session/set_model", sessionId=self.session, modelId=self.options["model"])
            else:
                self.emit("ready", self.session)
        elif method == "session/set_model":
            self.emit("ready", self.session)
        elif method == "session/prompt":
            self.finish({"end_turn": "completed", "cancelled": "cancelled"}.get(result["stopReason"], "failed"))

    def prompt(self, text):
        self.turn = self.call("session/prompt", sessionId=self.session, prompt=[{"type": "text", "text": text}])
        self.active = True

    def interrupt(self):
        self.send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self.session}})
        return True

    def request(self, msg) -> bool:
        p = msg["params"]
        if msg["method"] != "session/request_permission" or p["sessionId"] != self.session:
            return False
        choices = {"Deny": {"outcome": {"outcome": "cancelled"}}}
        detail = json.dumps(p["toolCall"].get("rawInput"), ensure_ascii=False)
        if detail != "null" and len(detail) <= 4096:
            for option in p["options"]:
                if option["kind"] == "allow_once":
                    choices["Allow once"] = {"outcome": {"outcome": "selected", "optionId": option["optionId"]}}
        self.ask(msg, p["toolCall"]["title"] + "\n" + detail[:4096], choices)
        return True

    def notification(self, method, p):
        if not self.active or method != "session/update" or p["sessionId"] != self.session:
            return
        u = p["update"]
        kind = u["sessionUpdate"]
        self.emit("accepted", self.turn)
        if kind == "agent_message_chunk" and u["content"]["type"] == "text":
            self.emit("text", u["content"]["text"])
        elif kind in ("tool_call", "tool_call_update"):
            self.emit("tool", None if u.get("status") in ("completed", "failed") else u.get("kind", "tool"))


class Claude(Adapter):
    def start(self, cwd, proxy, options, resume=None):
        self.session = resume
        self.cancelled = False
        self.capabilities.extend(["resume", "input"])
        self.send({"type": "control_request", "request_id": "init", "request": {"subtype": "initialize"}})

    def prompt(self, text):
        self.send({"type": "user", "message": {"role": "user", "content": text}})
        self.active = True

    def interrupt(self):
        self.send({"type": "control_request", "request_id": "cancel", "request": {"subtype": "interrupt"}})
        self.cancelled = True
        return True

    def respond(self, msg, result):
        req = msg["request"]
        updated = req["input"]
        if req["tool_name"] == "AskUserQuestion" and isinstance(result, str):
            updated = {**updated, "answers": {updated["questions"][0]["question"]: result}}
            result = True
        response = (
            {"behavior": "allow", "updatedInput": updated} if result else {"behavior": "deny", "message": "Denied"}
        )
        self.send(
            {
                "type": "control_response",
                "response": {"subtype": "success", "request_id": msg["request_id"], "response": response},
            }
        )

    def receive(self, msg):
        kind = msg["type"]
        if kind == "control_response":
            response = msg["response"]
            if response.get("subtype") != "success":
                raise ValueError("provider rejected control request")
            if response["request_id"] == "init":
                self.emit("ready", self.session)
            return
        if msg.get("parent_tool_use_id") or msg.get("isReplay"):
            return
        if self.session and msg.get("session_id") and msg["session_id"] != self.session:
            raise ValueError("wrong provider session")
        if kind == "control_cancel_request":
            for key, (request, _) in list(self.pending.items()):
                if request["request_id"] == msg["request_id"]:
                    del self.pending[key]
                    self.emit("withdraw", key)
            return
        if not self.active:
            return
        if kind == "system" and msg.get("subtype") == "init":
            if self.session and self.session != msg["session_id"]:
                raise ValueError("session replaced")
            self.session = msg["session_id"]
            self.emit("accepted", msg["session_id"])
        elif kind == "control_request":
            req = msg["request"]
            if req["subtype"] != "can_use_tool":
                raise ValueError("unsupported control request")
            detail = json.dumps(req["input"], ensure_ascii=False)
            if req["tool_name"] == "AskUserQuestion":
                questions = req["input"].get("questions")
                if (isinstance(questions, list) and len(questions) == 1 and isinstance(questions[0], dict)
                        and isinstance(questions[0].get("question"), str) and not questions[0].get("multiSelect")
                        and len(detail) <= 4096):
                    self.ask(msg, detail, {}, "input")
                else:
                    self.respond(msg, False)
            elif len(detail) <= 4096:
                self.ask(msg, req["tool_name"] + "\n" + detail, {"Allow once": True, "Deny": False})
            else:
                self.respond(msg, False)
        elif kind == "rate_limit_event" and msg.get("session_id") == self.session:
            info = msg.get("rate_limit_info") or {}
            if info.get("status") == "rejected":
                self.emit("incident", "throttle")
        elif kind == "assistant":
            if msg.get("error") == "authentication_failed":
                self.emit("incident", "auth")
            for block in msg["message"]["content"]:
                if block["type"] == "text":
                    self.emit("text", block["text"])
                elif block["type"] == "tool_use":
                    self.emit("tool", block["name"])
        elif kind == "result" and msg.get("session_id") == self.session:
            self.finish("cancelled" if self.cancelled else "failed" if msg.get("is_error") else "completed")
            self.cancelled = False


ADAPTERS = {"codex": Codex, "agy": ACP, "claude": Claude}
