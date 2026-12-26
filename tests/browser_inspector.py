"""Headless check of both real TermGrid HTTP hosts using temporary layouts."""
import shutil
import socket
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from playwright.sync_api import sync_playwright

from backend.app_factory import create_app
from backend.layout_runtime import LayoutRuntime
from backend.team_builder import builder_app
from tests._test_paths import ROOT, TEMP


def check(browser, builder):
    with TemporaryDirectory(dir=TEMP) as tmp, socket.socket() as sock:
        root = Path(tmp).resolve() / "TermGrid"
        config = root / "config"
        shutil.copytree(ROOT / "tests/fixtures/onboarding", config)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        path = config / "default.jsonc"
        path.write_text('{"profile":"default","workspaces":[{"workspace":"Workspace","panes":[]}]}')
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = builder_app(root, port) if builder else create_app()
        if not builder:
            app.state.termgrid.port = port
            app.state.termgrid.selected_layout = LayoutRuntime(path, root)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", loop="asyncio:SelectorEventLoop"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        with patch("backend.control.start", side_effect=AssertionError("Unexpected service launch")):
            thread.start()
            page = browser.new_page()
            page.set_default_timeout(6000)
            try:
                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.025)
                assert server.started, "Service failed to start"
                page.goto(f"http://127.0.0.1:{port}/")
                page.locator("[data-inspect-open]").first.click()
                frame = page.frame_locator(".inspect-dialog iframe")
                frame.locator("h1").filter(has_text="Teams:directory").wait_for()
                frame.locator("#close").click()
                page.locator(".inspect-dialog").wait_for(state="hidden")
            finally:
                page.close()
                server.should_exit = True
                thread.join(timeout=6)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for builder in (False, True):
            check(browser, builder)
            print("Builder" if builder else "TermGrid", "Inspector passed")
        browser.close()
