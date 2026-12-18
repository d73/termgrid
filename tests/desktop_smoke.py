"""Run after dotnet build tests/desktop. Requires Windows, WebView2 and TermGrid's Python environment."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.request import Request, urlopen

from tests._test_paths import ROOT, TEMP
from tests.browser_fixture import serve_browser_files
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout


@contextmanager
def chrome_session(port):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        sockets = []
        page.on("websocket", lambda ws: sockets.append(ws.url.split("?")[0]))
        page.goto(f"http://127.0.0.1:{port}/")
        expect(page.locator(".tab")).to_have_text(["Browser", "Legacy", "Shell"])
        page.locator(".tab").last.click()
        expect(page.locator(".tile")).to_have_count(1)
        page.wait_for_function("document.querySelector('.xterm') !== null")
        yield
        page.locator(".tab").first.click()
        assert any(path.endswith("/ws/term/BrowserPane") for path in sockets), sockets
        assert all(not path.endswith("/ws/term/Test") for path in sockets), sockets
        expect(page.locator("iframe")).to_have_count(1)
        browser.close()


def run():
    with RetryTemporaryDirectory(dir=TEMP) as tmp:
        directory = Path(tmp)
        app = isolated_app(directory)
        site = directory / "site"
        site.mkdir()
        (site / "index.html").write_text("""
            <textarea></textarea><input type=file><script>
            const box=document.querySelector('textarea'), input=document.querySelector('input');
            let file;
            input.onchange=()=>{file=input.files[0];box.value='draft385'};
            onmessage=()=>parent.postMessage(box.value==='draft385' && file===input.files[0]
              && file.name==='sample.txt' && file.size===9,'*');
            </script>""", encoding="utf-8")
        with serve_browser_files(site) as url:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            mixed = "--mixed" in sys.argv
            spaces = [
                {"workspace": "Tools", "id": "tools", "panes": [{"template": "terminal", "name": "Test"}]},
                {"workspace": "Chat", "id": "chat", "type": "web", "url": url},
            ]
            if mixed:
                for space in spaces:
                    space["type"] = "webview2"
                spaces.extend([
                    {"workspace": "Browser", "type": "chrome", "url": url},
                    {"workspace": "Legacy", "type": "web", "url": url},
                    {"workspace": "Shell", "type": "chrome",
                     "panes": [{"template": "terminal", "name": "BrowserPane", "id": "BrowserPane"}]},
                ])
            layout = write_layout(directory, spaces, recipes={"terminal": {
                "executable": sys.executable, "args": ["-u", "-c",
                    "import time\nfor i in range(240):\n    print('tick385'); time.sleep(0.25)"],
                "cwd": tmp, "autoStart": True, "ptyBridge": True,
            }}, settings={"theme": "system"}, keep_running=True, port=port)
            server = subprocess.Popen(
                [sys.executable, "-B", "-m", "backend.service"], cwd=app,
                env=os.environ | {"TERMGRID_INSTANCE_CONFIG": str(layout)},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            control = app / "logs" / "runtime" / "generic" / f".termgrid-control-{port}.json"
            try:
                deadline = time.monotonic() + 15
                while not control.is_file():
                    if server.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError("Isolated TermGrid failed to start")
                    time.sleep(0.1)
                with chrome_session(port) if mixed else nullcontext():
                    result = subprocess.run(
                        [ROOT / "tests/desktop/bin/Debug/net8.0-windows/Smoke.exe", str(port), tmp],
                        creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=70,
                    )
                print(result.stdout.decode(), result.stderr.decode(), flush=True)
                result.check_returncode()
            finally:
                try:
                    if control.exists():
                        token = json.loads(control.read_text(encoding="utf-8"))["token"]
                        request = Request(f"http://127.0.0.1:{port}/api/control/stop?force=true", data=b"{}",
                                          headers={"X-Control-Token": token, "Content-Type": "application/json"})
                        with urlopen(request, timeout=3):
                            server.wait(timeout=10)
                finally:
                    if server.poll() is None:
                        server.kill()
                        server.wait(timeout=5)


if __name__ == "__main__":
    run()
