"""Opt-in real browser presence test; uses a spare loopback port and no agent panes."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
    from .layout_fixture import write_pane_layout
else:
    from _test_paths import TEMP
    from layout_fixture import write_pane_layout



@unittest.skipUnless(os.environ.get("TERMGRID_TEST_BROWSER_PRESENCE") == "1", "opt-in headless browser test")
class BrowserPresenceTest(unittest.TestCase):
    def test_background_presence_and_close_stop(self):
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory(prefix="termgrid-presence-", dir=TEMP) as tmp:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            layout = write_pane_layout(Path(tmp), port=port)
            env = os.environ | {"TERMGRID_DATA_DIR": tmp, "TERMGRID_PORT": str(port),
                                "TERMGRID_INSTANCE_CONFIG": str(layout)}
            server = subprocess.Popen([sys.executable, "-m", "backend.service"], cwd=ROOT, env=env,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 20
                while True:
                    try:
                        urllib.request.urlopen(base + "/api/health", timeout=1).close()
                        break
                    except OSError:
                        if time.monotonic() > deadline or server.poll() is not None:
                            self.fail("isolated server failed to start")
                        time.sleep(0.2)
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER"))
                    context = browser.new_context()
                    page = context.new_page()
                    # Suppress heartbeats to prove the open presence socket alone holds the server.
                    page.route("**/api/heartbeat", lambda route: route.abort())
                    page.goto(base, wait_until="networkidle")
                    page.wait_for_timeout(2000)
                    other = context.new_page()
                    other.goto("about:blank")
                    other.bring_to_front()
                    # Headless Chrome does not mark background tabs hidden; freeze the page via CDP.
                    cdp = context.new_cdp_session(page)
                    cdp.send("Page.setWebLifecycleState", {"state": "frozen"})
                    other.wait_for_timeout(int(os.environ.get("TERMGRID_TEST_BACKGROUND_SECONDS", "370")) * 1000)
                    self.assertIsNone(server.poll(), "server stopped while the background page was connected")
                    page.close()
                    server.wait(timeout=25)
                    self.assertEqual(server.returncode, 0)
                    browser.close()
            finally:
                if server.poll() is None:
                    server.kill()
                    server.wait(timeout=10)
