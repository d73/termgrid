"""Short-lived, single-use WebSocket capabilities, scoped to a pane or presence."""

import secrets
import threading
import time


class Tickets:
    def __init__(self, ttl=30, clock=time.monotonic):
        self.ttl, self.clock = ttl, clock
        self._tickets = {}
        self._lock = threading.Lock()

    def issue(self, scope):
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self.clock()
            self._tickets = {k: v for k, v in self._tickets.items() if v[1] > now}
            self._tickets[token] = (scope, now + self.ttl)
        return token

    def consume(self, token, scope):
        with self._lock:
            value = self._tickets.pop(token, None)
            return bool(value and value[0] == scope and value[1] > self.clock())
