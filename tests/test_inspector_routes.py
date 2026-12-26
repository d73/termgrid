import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app_factory import create_app
from backend.paths import INSTALL_ROOT
from backend.team_builder import builder_app


class InspectorTests(unittest.TestCase):
    origin = "http://127.0.0.1:8791"

    def client(self, app):
        app.state.termgrid.port = 8791
        client = TestClient(app, base_url=self.origin, client=("127.0.0.1", 4321))
        self.addCleanup(client.close)
        return client

    def test_hosts(self):
        profile = INSTALL_ROOT.parent / "profiles" / "Example [team-01234567890123456789]"
        grid = create_app()
        grid.state.termgrid.layout = SimpleNamespace(
            root=INSTALL_ROOT, path=profile / "TermGrid/start.jsonc")
        offline = INSTALL_ROOT / "offline"
        builder = builder_app(offline, 8791)
        for app, root, directory, host in (
            (grid, INSTALL_ROOT, profile, "termgrid"), (builder, offline, None, "builder")
        ):
            with self.subTest(host=host):
                client = self.client(app)
                for asset in ("", "inspector.css", "inspector.js"):
                    response = client.get("/inspector/" + asset)
                    self.assertEqual(response.status_code, 200)
                    if not asset:
                        self.assertIn("frame-ancestors 'self'", response.headers["Content-Security-Policy"])
                blocked = client.get("/inspector/", headers={"Sec-Fetch-Site": "same-site"})
                self.assertEqual(blocked.status_code, 403)
                url = "/api/inspector/dump"
                token = app.state.termgrid.token
                for headers in ({"origin": self.origin}, {"x-termgrid-token": token},
                                {"origin": "https://example.org", "x-termgrid-token": token}):
                    self.assertEqual(client.post(url, json={}, headers=headers).status_code, 403)
                headers = {"origin": self.origin, "x-termgrid-token": token}
                data = {"profile_dir": "ignored", "teams_path": "ignored"}
                dispatch = Mock(return_value=[{"ok": True}])
                with patch.dict(sys.modules, {"object_kernel.live": SimpleNamespace(dispatch=dispatch)}):
                    self.assertEqual(client.post(url, json=data, headers=headers).json(), [{"ok": True}])
                    dispatch.assert_called_once_with(directory, root / "config/teams.jsonc",
                                                     "dump", data, host=host)
                    dispatch.side_effect = ValueError("invalid operation")
                    response = client.post(url, json={}, headers=headers)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json(), {"error": "invalid operation"})

    def test_builder_frame(self):
        response = self.client(builder_app(INSTALL_ROOT, 8791)).get("/")
        self.assertIn(self.origin + "/inspector/", response.headers["Content-Security-Policy"])
