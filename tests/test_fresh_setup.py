"""Opt-in end-to-end install with fake agents, on the isolated test desktop."""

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
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



@unittest.skipUnless(os.environ.get("TERMGRID_TEST_FRESH_SETUP") == "1", "fresh setup is opt-in")
class FreshSetupTests(unittest.TestCase):
    def test_install_and_fake_team(self):
        self.assertTrue(os.environ.get("TERMGRID_TEST_DESKTOP"), "must run on the isolated desktop")
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            base = Path(directory)
            app = base / "termgrid"
            app.mkdir()
            shutil.copytree(ROOT / "termgrid", app / "termgrid", ignore=shutil.ignore_patterns("__pycache__"))
            for filename in (
                "start.bat",
                "start-termgrid.vbs",
                "setup-termgrid.pyw",
                "setup-notice.ps1",
                "pyproject.toml",
                "requirements.lock",
            ):
                shutil.copy2(ROOT / filename, app / filename)
            # Do not open an Edge window for the installer part of this test.
            (app / "termgrid" / "launcher.py").write_text(
                "from pathlib import Path\nPath('setup-launched').write_text('ok')\n", encoding="utf-8"
            )
            agent = base / "fake-agentchattr"
            agent.mkdir()
            (agent / "wrapper.py").write_text(
                "import sys,time\nfrom pathlib import Path\n"
                "with Path('starts.txt').open('a') as f: f.write(sys.argv[1]+'\\n')\ntime.sleep(60)\n",
                encoding="utf-8",
            )
            for name in ("wrapper_pty.py", "pty_bridge.py", "pty_activity.py"):
                (agent / name).touch()
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env["TERMGRID_AGENTCHATTR_DIR"] = str(agent)
            env["TERMGRID_AGENT_PYTHON"] = str(app / ".venv" / "Scripts" / "python.exe")
            env["TERMGRID_SETUP_PYTHONW"] = str(Path(sys.executable).with_name("pythonw.exe"))
            # Fresh defaults enable support services. Keep this integration test
            # from touching the host's real dashboard or Gateway tray helper.
            env["TERMGRID_DASHBOARD_DIR"] = str(base / "missing-dashboard")
            env["TERMGRID_GATEWAY_HELPER"] = str(base / "missing-gateway" / "gateway-tray.ahk")
            env["TERMGRID_AHK_EXE"] = str(base / "missing-autohotkey.exe")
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
            target = app / ".venv" / "Scripts" / "python.exe"
            subprocess.run(
                [str(target), "-c", "import fastapi,uvicorn,websockets,winpty,pyte"],
                cwd=app,
                env=env,
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                env["TERMGRID_PORT"] = str(sock.getsockname()[1])
            server = subprocess.Popen(
                [str(target), "-m", "termgrid.service"],
                cwd=app,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    try:
                        with urlopen(f"http://127.0.0.1:{env['TERMGRID_PORT']}/api/bootstrap", timeout=0.5) as response:
                            panes = json.load(response)["panes"]
                        break
                    except OSError:
                        if server.poll() is not None:
                            self.fail("fresh server exited during startup")
                        time.sleep(0.2)
                else:
                    self.fail("fresh server did not start")
                self.assertEqual(len(panes), 5)
                self.assertEqual(
                    (agent / "starts.txt").read_text().splitlines(), ["claude", "antigravity", "codex", "codex"]
                )
                self.assertTrue(all(p["status"] == "running" for p in panes))
            finally:
                server.terminate()
                server.wait(timeout=10)
