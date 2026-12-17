"""Quota-pause v1 interpretation and reporting for a verified pane session.

Managed providers use in-memory credentials. Legacy hook reporting retains
the separate file-based credential path.
"""

import asyncio
import http.client
import ipaddress
import json
import re
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

REPORT_PATH = "/api/quota-pause/v1/reports"
RECOVERED = "recovered"
PAUSED = "quota_paused"


@dataclass(frozen=True)
class ClaudeHookEvent:
    name: str
    provider_session: str
    main_session: bool = False
    interrupted: bool = False
    replayed: bool = False
    continuation: bool = False
    error: str | None = None
    quota_exhausted: bool = False
    spend_limit_exhausted: bool = False
    successful: bool = False
    # The trusted bridge resolves the provider-reported date and zone. Missing
    # or ambiguous dates, zones and DST folds are supplied as None.
    retry_at: datetime | None = None


def _retry_at(value):
    if value is None or value.utcoffset() is None:
        return None
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def interpret_claude_hook(event, provider_session):
    """Interpret normalized metadata only, after source identity is verified."""
    if not isinstance(event, ClaudeHookEvent) or event.provider_session != provider_session:
        return None
    if not event.main_session or event.interrupted or event.replayed or event.continuation:
        return None
    if event.name == "Stop" and event.successful:
        return {"state": RECOVERED, "reason": None, "retry_at": None}
    if event.name != "StopFailure":
        return None
    confirmed = (
        (event.error == "rate_limit" and event.quota_exhausted)
        or (event.error == "billing_error" and event.spend_limit_exhausted)
    )
    if not confirmed:
        return None
    if event.quota_exhausted and event.spend_limit_exhausted:
        reason = "both"
    elif event.quota_exhausted:
        reason = "quota"
    else:
        reason = "spend_limit"
    return {"state": PAUSED, "reason": reason, "retry_at": _retry_at(event.retry_at)}


class QuotaEndpoint:
    """Loopback transport shared by file and in-memory credential owners."""

    def __init__(self, origin, *, agent, generation):
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in ("http", "https")
            or parsed.username is not None or parsed.password is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or not parsed.hostname or not ipaddress.ip_address(parsed.hostname).is_loopback
        ):
            raise ValueError("Quota reports require a numeric loopback room origin")
        self._connection = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        self._host, self._port = parsed.hostname, parsed.port
        self.agent, self.generation = agent, generation

    def _post(self, token, seq, state):
        body = {"version": 1, "agent": self.agent, "session": self.generation, "seq": seq} | state
        connection = self._connection(self._host, self._port, timeout=3)
        try:
            connection.request("POST", REPORT_PATH, json.dumps(body), {
                "Authorization": "Bearer " + token, "Content-Type": "application/json",
            })
            response = connection.getresponse()
            if response.status == 429 or response.status >= 500:
                return "retry"
            expected = {200: ("accepted", "duplicate"), 400: ("invalid",), 403: ("denied",), 409: ("stale",)}
            if response.status not in expected:
                return "invalid"
            ack = json.loads(response.read(1024))
            if not isinstance(ack, dict) or ack.get("result") not in expected[response.status]:
                return "invalid"
            if response.status == 200 and (type(ack.get("seq")) is not int or ack["seq"] != seq):
                return "invalid"
            return ack["result"]
        except (OSError, http.client.HTTPException):
            return "retry"
        except (ValueError, UnicodeError):
            return "invalid"
        finally:
            connection.close()


class QuotaReporter(QuotaEndpoint):
    """Reporting client for an operator-provisioned, isolated credential file."""

    def __init__(self, origin, credential_file, *, agent, generation):
        super().__init__(origin, agent=agent, generation=generation)
        self._credential_file = credential_file

    def send(self, seq, state):
        try:
            with self._credential_file.open(encoding="utf-8") as stream:
                line = stream.read(512)
        except (OSError, UnicodeError):
            return "denied"
        match = re.fullmatch(r"QUOTA_PRODUCER_TOKEN=([A-Za-z0-9_-]+)\n?", line)
        if not match:
            return "denied"
        return self._post(match[1], seq, state)


class PaneQuotaSession:
    """Pane-loop state for a single trusted Claude source and pane generation."""

    def __init__(self, source, provider_session, reporter):
        self.source = source
        self.provider_session = provider_session
        self.reporter = reporter
        self.state = None
        self.sequence = 0
        self._pending = deque()
        self._delivery = None
        self._blocked = False

    def observe(self, source, event):
        if source is not self.source:
            return False
        state = interpret_claude_hook(event, self.provider_session)
        if state is None or state == self.state or (self.state is None and state["state"] == RECOVERED):
            return False
        self.state = state
        self.sequence += 1
        if not self._blocked:
            self._pending.append((self.sequence, state))
            if self._delivery is None:
                self._delivery = asyncio.create_task(self._deliver())
        return True

    async def _deliver(self):
        delay = 0.5
        try:
            while self._pending:
                sequence, state = self._pending[0]
                result = await asyncio.to_thread(self.reporter.send, sequence, state)
                if result in ("denied", "invalid", "stale"):
                    # A stale binding requires the trusted service to reconcile externally.
                    self._blocked = True
                    self._pending.clear()
                    return
                if result in ("accepted", "duplicate"):
                    # The receiver needs the recovery before it can start a new grace period.
                    self._pending.popleft()
                    delay = 0.5
                else:
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 10)
        finally:
            self._delivery = None

    def close(self):
        self._blocked = True
        self._pending.clear()
        if self._delivery is not None:
            self._delivery.cancel()
