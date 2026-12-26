import unittest
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app_factory import create_app
from backend.web_workspace import web_url


class WebWorkspaceTests(unittest.TestCase):
    def test_ports_and_paths(self):
        for port in (8765, "8765"):
            self.assertEqual(web_url("https://EXAMPLE.org/docs?q=2#page", port),
                             "https://example.org:8765/docs?q=2#page")
        self.assertEqual(web_url("http://[::1]:8000"), "http://[::1]:8000")

    def test_invalid_destinations(self):
        for url in ("javascript:alert(1)", "file:///tmp", "//host", "https://a@host", "http://*.org",
                    "http://host;script-src", r"http://host\path", "http://host\n", "http://127.1",
                    "http://host:0", "http://host:65536", "http://host:"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                web_url(url)
        for port in (0, -1, 65536, False, 1.2, "80/path", " 80"):
            with self.subTest(port=port), self.assertRaises(ValueError):
                web_url("http://localhost", port)
        with self.assertRaises(ValueError):
            web_url("http://localhost:80", 81)

    def test_frames_limited_to_configured_origins(self):
        app = create_app()
        state = app.state.termgrid
        state.port = 8791
        spaces = [{"name": "Terminal"}]
        state.layout = SimpleNamespace(chat_port=52041, config=SimpleNamespace(workspaces=spaces))
        client = TestClient(app, base_url="http://127.0.0.1:8791", client=("127.0.0.1", 4321))
        self.addCleanup(client.close)
        editor = "http://127.0.0.1:8791/static/design/Theme-Editor.html"
        self.assertTrue(client.get("/").headers["Content-Security-Policy"].endswith(f"frame-src {editor} http://127.0.0.1:8791/inspector/ http://127.0.0.1:52041"))
        editor_policy = client.get(editor).headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'self'", editor_policy)
        self.assertIn("default-src 'none'", editor_policy)
        self.assertIn("frame-ancestors 'none'", client.get("/static/style.css").headers["Content-Security-Policy"])
        spaces.extend({"type": "web", "url": url} for url in (
            "http://127.0.0.1:8791", "http://localhost:8765", "https://example.org/docs?p=1",
            "https://example.org/other"))
        policy = client.get("/").headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertTrue(policy.endswith(f"frame-src {editor} http://127.0.0.1:8791/inspector/ http://127.0.0.1:52041 http://localhost:8765 https://example.org"))
        self.assertEqual(client.get("/api/chat-workspace").status_code, 404)
