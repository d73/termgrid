"""Opt-in headless UI/real ConPTY integration against a separate server checkout.

Set TERMGRID_SERVER_ROOT, TERMGRID_SERVER_PYTHON and optionally TERMGRID_SERVER_PYTHONPATH.
All server data and child processes are isolated and removed when the test exits.
"""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
    from .layout_fixture import isolated_app, write_pane_layout
else:
    from _test_paths import TEMP
    from layout_fixture import isolated_app, write_pane_layout

SERVER_ROOT = Path(os.environ["TERMGRID_SERVER_ROOT"])
SERVER_PYTHON = os.environ["TERMGRID_SERVER_PYTHON"]

with tempfile.TemporaryDirectory(prefix="termgrid-e2e-", dir=TEMP) as tmp:
    app = isolated_app(Path(tmp), source=SERVER_ROOT)
    data = app / 'logs' / 'runtime' / 'generic'
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    layout = write_pane_layout(Path(tmp), [{
        "id": "test", "title": "Test", "role": "shell", "shellType": "cmd",
        "command": [os.environ.get("COMSPEC") or shutil.which("cmd.exe"), "/Q", "/K"],
        "cwd": tmp,
    }], port=port)
    base = f"http://127.0.0.1:{port}"
    env = os.environ | {
        "TERMGRID_INSTANCE_CONFIG": str(layout),
        "TERMGRID_STATIC_DIR": str(ROOT / "static"),
        "PYTHONPATH": os.environ.get("TERMGRID_SERVER_PYTHONPATH", ""),
    }
    server = subprocess.Popen(
        [SERVER_PYTHON, "-m", "backend.service"],
        cwd=app,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=1) as response:
                    assert json.load(response)["ok"]
                break
            except OSError:
                if server.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("isolated termgrid server failed to start") from None
                time.sleep(0.1)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
                args=["--disable-gpu"],
            )
            context = browser.new_context(viewport={"width": 1280, "height": 760})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            frames = []
            sent_frames = []
            terminal_sockets = []

            def record_socket(ws):
                if "/ws/term/" in ws.url:
                    terminal_sockets.append(ws)
                ws.on("framereceived", lambda payload: frames.append(payload))
                ws.on("framesent", lambda payload: sent_frames.append(payload))

            page.on("websocket", record_socket)
            failures = []
            page.on(
                "response",
                lambda response: (
                    failures.append(f"{response.status} {response.url.split('?')[0]}")
                    if response.status >= 400
                    else None
                ),
            )
            page.goto(base, wait_until="networkidle")
            page.get_by_role("button", name="Start pane").click()
            try:
                page.get_by_role("button", name="Restart pane").wait_for(timeout=10000)
            except Exception:
                print(
                    "UI notice:",
                    page.locator(".notice").inner_text(),
                    "HTTP failures:",
                    failures,
                    "page errors:",
                    errors,
                )
                raise
            terminal = page.locator(".tile .xterm-helper-textarea")
            terminal.focus()
            page.locator(".tile .read-only").wait_for(state="hidden", timeout=10000)
            page.wait_for_timeout(150)
            assert any(isinstance(frame, str) and "resize" in frame for frame in sent_frames)
            page.keyboard.type("set /a 247+539")
            page.keyboard.press("Enter")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                page.wait_for_timeout(100)
                output = b"".join(frame for frame in frames if isinstance(frame, bytes))
                if b"786" in output:
                    break
            else:
                raise AssertionError(f"No expected terminal output. Page errors: {errors}; HTTP failures: {failures}")
            page.wait_for_timeout(400)
            page.locator(".tile-head").first.focus()
            page.keyboard.press("Alt+ArrowRight")
            changed = page.locator(".tile").first.evaluate("(e) => e.style.gridColumn")
            page.wait_for_timeout(500)
            page.on("dialog", lambda dialog: dialog.accept())
            page.reload(wait_until="networkidle")
            assert page.locator(".tile").first.evaluate("(e) => e.style.gridColumn") == changed
            second = context.new_page()
            second.goto(base, wait_until="networkidle")
            page.locator(".tile .xterm-helper-textarea").focus()
            page.locator(".tile .read-only").wait_for(state="hidden", timeout=10000)
            page.wait_for_timeout(150)
            previous_size = next(
                json.loads(frame)["resize"] for frame in reversed(sent_frames)
                if isinstance(frame, str) and "resize" in json.loads(frame)
            )
            sent_frames.clear()
            frames.clear()
            socket_count = len(terminal_sockets)
            second.get_by_role("button", name="Restart pane").click()
            second.locator(".dialog").get_by_role("button", name="Restart pane").click()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                page.wait_for_timeout(100)
                if any(isinstance(frame, str) and "resize" in json.loads(frame) for frame in sent_frames):
                    break
            else:
                raise AssertionError(f"Retained owner sent no resize after the restart. HTTP failures: {failures}")
            assert any(isinstance(frame, str) and json.loads(frame).get("started") for frame in frames)
            assert [json.loads(frame)["resize"] for frame in sent_frames
                    if isinstance(frame, str) and "resize" in json.loads(frame)] == [previous_size]
            assert len(terminal_sockets) == socket_count
            assert page.locator(".tile .read-only").is_hidden()
            second.locator(".tile .xterm-helper-textarea").focus()
            second.locator(".tile .read-only").wait_for(state="hidden", timeout=10000)
            page.locator(".tile .read-only").wait_for(state="visible", timeout=10000)
            context.route("**/api/heartbeat", lambda route: route.abort())
            page.wait_for_timeout(12000)
            with urllib.request.urlopen(base + "/api/health", timeout=2) as response:
                assert json.load(response)["ok"], "open WebSocket should keep server alive without heartbeats"
            assert not errors, errors
            print("PASS: real cmd pane start, output, resize, retained-owner restart, reload, ownership and presence")
            browser.close()
    finally:
        control = data / f".termgrid-control-{port}.json"
        if server.poll() is None and control.exists():
            token = json.loads(control.read_text(encoding="utf-8"))["token"]
            request = urllib.request.Request(
                base + "/api/control/stop?force=true",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json", "X-Control-Token": token},
            )
            try:
                urllib.request.urlopen(request, timeout=3).close()
                server.wait(timeout=15)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if server.poll() is None:
            server.kill()
            server.wait(timeout=5)
