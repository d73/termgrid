import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import picker
from backend.team_config import profile_name
from backend.paths import team_folder
from backend.chat_profile import chat_environment


class PickerTests(unittest.TestCase):
    def setUp(self):
        parent = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = parent / "TermGrid"
        config = parent / "aiChat/config"
        config.mkdir(parents=True)
        (config / "config.toml").write_bytes(b"[server]")
        (config / "settings.json").write_bytes(b'{"title":"shared"}')
        self.enterContext(patch.object(picker, "app_root", return_value=self.root))
        self.profile = self.team("alpha")
        self.endpoint = dict(port=52100, mcp_port=52101, pid=1234)

    def team(self, name):
        path = team_folder(self.root, name, profile_name(name)) / "start.jsonc"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(profile=profile_name(name))))
        return path

    def test_per_team_settings(self):
        alpha = chat_environment(self.root, self.profile)
        beta = chat_environment(self.root, self.team("beta"))
        home = Path(alpha["DTU_CHAT_HOME"])
        self.assertEqual(home, self.profile.parent.parent / "aiChat")
        (home / "config/settings.json").write_bytes(b'{"title":"alpha"}')
        self.assertEqual((Path(beta["DTU_CHAT_HOME"]) / "config/settings.json").read_bytes(), b"{}")
        self.assertEqual(chat_environment(self.root, self.profile), alpha)
        self.assertEqual((home / "config/settings.json").read_bytes(), b'{"title":"alpha"}')
        self.assertNotEqual(alpha["AICHAT_DATA_DIR"], beta["AICHAT_DATA_DIR"])
        self.assertNotEqual(alpha["AICHAT_UPLOAD_DIR"], beta["AICHAT_UPLOAD_DIR"])

    def test_verified_handoff_only(self):
        home = Path(chat_environment(self.root, self.profile)["DTU_CHAT_HOME"])
        (home / "logs/web-port-runtime.json").write_text(json.dumps(self.endpoint))
        with patch.object(picker.http.client, "HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            body = dict(self.endpoint, service="aichat", profile=profile_name("alpha"), ready=True)
            response.read.return_value = json.dumps(body).encode()
            env, record = picker.prepare(self.profile, print, self.endpoint)
            self.assertEqual(record, self.endpoint)
            self.assertEqual(env["AICHAT_PORT"], "52100")
            self.assertEqual(env["AICHAT_MCP_HTTP_PORT"], "52101")
            for mismatch in [dict(profile="beta"), dict(pid=4321), dict(mcp_port=52102),
                             dict(service="dchatroom"), dict(ready=False)]:
                response.read.return_value = json.dumps(body | mismatch).encode()
                with self.assertRaises(RuntimeError):
                    picker.prepare(self.profile, print, self.endpoint)
            with self.assertRaises(RuntimeError):
                picker.prepare(self.profile, print, self.endpoint | dict(port=52107))

    def test_restore_missing_runtime_only_after_live_handshake(self):
        env = chat_environment(self.root, self.profile)
        logs = Path(env["DTU_CHAT_HOME"]) / "logs"
        runtime = logs / "web-port-runtime.json"
        owner = self.endpoint | {"profile": env["DTU_CHAT_ID"]}
        with (patch.object(picker, "lock_owner", return_value=owner),
              patch.object(picker, "locked", return_value=True),
              patch.object(picker, "ready", return_value=False) as probe):
            self.assertIsNone(picker.current_endpoint(runtime, logs / "server.lock", env["DTU_CHAT_ID"]))
            self.assertFalse(runtime.exists())
            probe.return_value = True
            self.assertEqual(picker.prepare(self.profile, print)[1], self.endpoint)
            self.assertEqual(picker.endpoint_from(runtime), self.endpoint)

    def test_blocked_start_pid(self):
        logs = Path(chat_environment(self.root, self.profile)["DTU_CHAT_HOME"]) / "logs"
        lock = logs / "server.lock"
        with patch.object(picker, "locked", return_value=True), patch.object(picker, "ready", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "PID unavailable"):
                picker.prepare(self.profile, print)
            (logs / "web-port-runtime.json").write_text(json.dumps(self.endpoint))
            with self.assertRaisesRegex(RuntimeError, "Last recorded aiChat PID 1234"):
                picker.prepare(self.profile, print)
            lock.write_bytes(b'0{"pid": 5678}')
            with self.assertRaisesRegex(RuntimeError, "Last recorded aiChat PID 5678"):
                picker.prepare(self.profile, print)

    def test_reject_non_team(self):
        with self.assertRaises(ValueError):
            picker.prepare(self.root / "config/default.jsonc", print)
