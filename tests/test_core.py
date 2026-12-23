import unittest

from backend.core import Presence, local_headers, token_matches


class SecurityTests(unittest.TestCase):
    def test_local_origin_and_host(self):
        self.assertTrue(local_headers("127.0.0.1:8791", "http://127.0.0.1:8791", 8791))
        for host, origin in [
            ("evil:8791", None),
            ("localhost:8791", "http://["),
            ("localhost:8791", "http://localhost:8791?"),
            ("localhost:8791", "http://evil:8791"),
            ("localhost:8791", "http://localhost:8791/path"),
            ("localhost:80", None),
        ]:
            self.assertFalse(local_headers(host, origin, 8791))
        self.assertTrue(token_matches("abc", "abc"))
        self.assertFalse(token_matches("", "abc"))
        self.assertFalse(token_matches("á", "abc"))

    def test_socket_prevents_minimized_window_shutdown(self):
        now = [0]
        p = Presence(clock=lambda: now[0])
        now[0] = 29
        self.assertFalse(p.expired())
        p.connected("socket")
        now[0] = 1000
        self.assertFalse(p.expired())
        p.connected("second")
        p.disconnected("socket")
        self.assertFalse(p.expired())
        p.disconnected("second")
        self.assertTrue(p.expired())

    def test_heartbeat_cannot_delay_final_disconnect(self):
        p = Presence()
        p.heartbeat("early")
        p.connected("window")
        p.disconnected("window")
        p.heartbeat("late")
        self.assertTrue(p.expired())
        p.connected("replacement")
        self.assertFalse(p.expired())

    def test_startup_without_a_socket(self):
        now = [0]
        p = Presence(clock=lambda: now[0])
        now[0] = 30
        self.assertTrue(p.expired())
