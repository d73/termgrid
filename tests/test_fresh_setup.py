"""Opt-in end-to-end install and generic server startup on the isolated desktop."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from backend.launch_entry import apply_config

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



@unittest.skipUnless(os.environ.get("TERMGRID_TEST_FRESH_SETUP") == "1", "fresh setup is opt-in")
class FreshSetupTests(unittest.TestCase):
    def test_install_and_start_generic_server(self):
        self.assertTrue(os.environ.get("TERMGRID_TEST_DESKTOP"), "must run on the isolated desktop")
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            base = Path(directory)
            app = base / "termgrid"
            app.mkdir()
            shutil.copytree(ROOT / "backend", app / "backend", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "scripts", app / "scripts")
            shutil.copytree(ROOT / "static", app / "static")
            for filename in ("start.bat", "default-configs.jsonc", "requirements.lock", "templates.jsonc"):
                shutil.copy2(ROOT / filename, app / filename)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            config = app / "generic.jsonc"
            config.write_text(json.dumps({"profile": "generic", "port": port, "data_dir": "data/generic",
                                          "workspaces": [{"workspace": "Workspace", "panes": []}]}),
                              encoding="utf-8")
            # Verify that setup invokes the launcher with the expected profile.
            (app / "backend" / "launcher.py").write_text(
                "import os\nfrom pathlib import Path\n"
                "def main():\n"
                "    Path('setup-launched').write_text(os.environ['TERMGRID_PROFILE'])\n"
                "    return 0\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env["TERMGRID_SETUP_PYTHONW"] = str(Path(sys.executable).with_name("pythonw.exe"))
            env.pop("TERMGRID_PYTHONW", None)
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(app / "start.bat")],
                cwd=app,
                env=env,
                timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertEqual(result.returncode, 0)
            deadline = time.monotonic() + 95
            while not (app / "setup-launched").exists() and time.monotonic() < deadline:
                time.sleep(0.2)
            log_path = app / "data" / "setup.log"
            log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else "No setup log"
            self.assertTrue((app / "setup-launched").exists(), log)
            self.assertEqual((app / "setup-launched").read_text(), "generic")
            target = app / ".venv" / "Scripts" / "python.exe"
            subprocess.run(
                [str(target), "-c", "import fastapi,uvicorn,websockets,winpty,pyte"],
                cwd=app,
                env=env,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            apply_config(config, env)
            server = subprocess.Popen(
                [str(target), "-m", "backend.service"],
                cwd=app,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                opener = build_opener(ProxyHandler({}))
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    try:
                        with opener.open(f"http://127.0.0.1:{port}/api/bootstrap", timeout=0.5) as response:
                            boot = json.load(response)
                        break
                    except OSError:
                        if server.poll() is not None:
                            self.fail("fresh server exited during startup")
                        time.sleep(0.2)
                else:
                    self.fail("fresh server did not start")
                self.assertEqual(boot["profile"], "generic")
                self.assertEqual(boot["panes"], [])
                self.assertEqual([workspace["name"] for workspace in boot["settings"]["workspaces"]], ["Workspace"])
            finally:
                server.terminate()
                server.wait(timeout=10)
