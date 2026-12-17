"""Short-lived, single-use WebSocket capabilities, scoped to a pane or presence."""

import secrets
import threading
import time
from collections import OrderedDict

MAX_TICKETS = 4096


class Tickets:
    def __init__(self, ttl=30, clock=time.monotonic):
        self.ttl, self.clock = ttl, clock
        self._tickets = OrderedDict()
        self._lock = threading.Lock()

    def issue(self, scope):
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self.clock()
            # Common TTL and monotonic timestamps keep insertion order equal to expiry order.
            while self._tickets:
                _, expiry = next(iter(self._tickets.values()))
                if expiry > now and len(self._tickets) < MAX_TICKETS:
                    break
                self._tickets.popitem(last=False)
            self._tickets[token] = (scope, now + self.ttl)
        return token

    def consume(self, token, scope):
        with self._lock:
            value = self._tickets.pop(token, None)
            return bool(value and value[0] == scope and value[1] > self.clock())
