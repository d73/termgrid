"""Opt-in Windows first-run setup check on the isolated desktop."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

if __package__:
    from ._test_paths import ROOT, TEMP
    from .layout_fixture import RetryTemporaryDirectory
else:
    from _test_paths import ROOT, TEMP
    from layout_fixture import RetryTemporaryDirectory


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_FRESH_SETUP") == "1", "fresh setup is opt-in")
class FreshSetupTests(unittest.TestCase):
    def test_fresh_install(self):
        self.assertTrue(os.environ.get("TERMGRID_TEST_DESKTOP"), "must run on the isolated desktop")
        with RetryTemporaryDirectory(dir=TEMP) as directory:
            app = Path(directory) / "termgrid"
            app.mkdir()
            for name in ("backend", "scripts", "static"):
                shutil.copytree(ROOT / name, app / name, ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("config/default.jsonc", "config/default.template.jsonc", "config/example.config.jsonc"):
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, app / name)
            for name in ("start.bat", "stop.bat", "restart.bat"):
                shutil.copy2(ROOT / name, app / name)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            config = app / "config" / "default.jsonc"
            config.write_text(json.dumps({
                "profile": "default", "port": port, "keep_running_without_browser": True,
                "workspaces": [{"workspace": "Workspace", "panes": []}],
            }), encoding="utf-8")
            # Keep the real launcher entry, service startup and control path.
            # Replace the browser-facing launcher so tests open no windows.
            (app / "backend" / "launcher.py").write_text(
                "import sys\nfrom pathlib import Path\n"
                "from backend.control import start\nfrom backend.instance import Profile\n"
                "def main(layout):\n"
                "    start(Profile(Path.cwd(), layout.path, layout.profile))\n"
                "    marker = Path('setup-launched.tmp')\n"
                "    marker.write_text(sys.prefix)\n"
                "    marker.replace('setup-launched')\n"
                "    return 0\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONDONTWRITEBYTECODE",
                         "TERMGRID_DATA_DIR", "TERMGRID_INSTANCE_CONFIG", "TERMGRID_PROFILE", "TERMGRID_PORT",
                         "TERMGRID_SETUP_PYTHONW", "TERMGRID_PYTHONW"):
                env.pop(name, None)

            def run(*command, check=True):
                return subprocess.run(command, cwd=app, env=env, check=check, capture_output=True,
                                      timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)

            def batch(script, *options, check=True):
                result = run(os.environ["ComSpec"], "/d", "/c", script, *options, check=False)
                if check:
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                return result

            env["TERMGRID_SETUP_PYTHONW"] = str(Path(sys.executable).with_name("pythonw.exe"))
            target = app / "data" / ".venv"
            marker = app / "setup-launched"

            def assert_started(expected_workspace):
                deadline = time.monotonic() + 95
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.2)
                log_path = app / "data" / "logs" / "setup.log"
                log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else "No setup log"
                self.assertTrue(marker.exists(), log)
                self.assertEqual(Path(marker.read_text()), target)
                with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/bootstrap", timeout=3) as response:
                    boot = json.load(response)
                self.assertEqual(boot["profile"], "default")
                self.assertEqual(boot["panes"], [])
                self.assertEqual([workspace["name"] for workspace in boot["settings"]["workspaces"]],
                                 [expected_workspace])
                marker.unlink()

            try:
                batch("start.bat")
                assert_started("Workspace")
                batch("restart.bat", "--force")
                assert_started("Workspace")
                batch("stop.bat", "--force")

                personal = config.parent / "layouts" / "default.local.jsonc"
                personal.parent.mkdir(exist_ok=True)
                personal.write_text(config.read_text(encoding="utf-8").replace('"Workspace"', '"Personal"'),
                                    encoding="utf-8")
                batch("start.bat")
                assert_started("Personal")
                batch("restart.bat", "--force")
                assert_started("Personal")
                batch("stop.bat", "--force")

                batch("start.bat", "--config", "config/default.jsonc")
                assert_started("Workspace")
                batch("restart.bat", "--config", "config/default.jsonc", "--force")
                assert_started("Workspace")
                batch("stop.bat", "--config", "config/default.jsonc", "--force")
                self.assertFalse(list((app / "backend").rglob("__pycache__")))
                self.assertFalse(list((app / "scripts").rglob("__pycache__")))
            finally:
                batch("stop.bat", "--force", check=False)
                batch("stop.bat", "--config", "config/default.jsonc", "--force", check=False)
