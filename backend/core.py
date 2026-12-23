"""Security and presence primitives for the loopback terminal service."""

import hmac
import time


def local_headers(host, origin, port):
    """Require an exact loopback host/port and, when present, same origin."""
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if host.lower() not in allowed:
        return False
    if origin is None:
        return True
    return origin.isascii() and origin.lower() == f"http://{host.lower()}"


def token_matches(given, expected):
    return bool(expected and given) and given.isascii() and hmac.compare_digest(given, expected)


class Presence:
    def __init__(self, grace=10, startup_grace=30, clock=time.monotonic):
        self.clock, self.grace = clock, grace
        self.sockets = set()
        self.heartbeats = {}
        self.startup_deadline = clock() + startup_grace

    def connected(self, connection):
        self.sockets.add(connection)
        self.startup_deadline = None
        self.heartbeats.clear()

    def disconnected(self, connection):
        self.sockets.discard(connection)

    def heartbeat(self, client_id):
        # Heartbeats can cover startup, but must not extend a closed session.
        if self.startup_deadline is not None:
            self.heartbeats[client_id] = self.clock()

    def expired(self):
        if self.startup_deadline is None:
            return not self.sockets
        now = self.clock()
        self.heartbeats = {k: t for k, t in self.heartbeats.items() if now - t < self.grace}
        return now >= self.startup_deadline and not self.heartbeats
