"""Security and presence primitives for the loopback terminal service."""

import hmac
import time
from urllib.parse import urlsplit


def local_headers(host, origin, port):
    """Require an exact loopback host/port and, when present, same origin."""
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if host.lower() not in allowed:
        return False
    if origin is None:
        return True
    parsed = urlsplit(origin)
    return (
        parsed.scheme == "http"
        and parsed.netloc.lower() == host.lower()
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
    )


def token_matches(given, expected):
    return bool(expected and given) and hmac.compare_digest(given, expected)


class Presence:
    def __init__(self, grace=10, startup_grace=30, clock=time.monotonic):
        self.clock, self.grace = clock, grace
        self.sockets = set()
        self.heartbeats = {}
        self.empty_since = clock() + startup_grace - grace

    def connected(self, connection):
        self.sockets.add(connection)
        self.empty_since = None

    def disconnected(self, connection):
        self.sockets.discard(connection)
        if not self.sockets and self.empty_since is None:
            self.empty_since = self.clock()

    def heartbeat(self, client_id):
        self.heartbeats[client_id] = self.clock()
        if not self.sockets:
            self.empty_since = self.clock()

    def expired(self):
        now = self.clock()
        self.heartbeats = {k: t for k, t in self.heartbeats.items() if now - t < self.grace}
        if self.sockets:
            self.empty_since = None
            return False
        if self.heartbeats:
            return False
        if self.empty_since is None:
            self.empty_since = now
        return now - self.empty_since >= self.grace
