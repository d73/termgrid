"""Headless badge verification through the real UI and a stub pane socket."""

import json
import os
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PAUSE = {"state": "quota_paused", "reason": "both", "retry_at": "2026-12-13T12:10:00Z"}
RECOVERY = {"state": "recovered", "reason": None, "retry_at": None}


def check_badge(page, base_url, output):
    sockets = {}
    input_frames = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def pane_socket(socket):
        pane_id = socket.url.split("/ws/term/", 1)[1].split("?", 1)[0]
        sockets[pane_id] = socket
        socket.on_message(lambda frame: input_frames.append(frame) if isinstance(frame, bytes) else None)
        socket.send(json.dumps({"inputOwner": False}))
        socket.send(json.dumps({"replayEnd": True}))

    page.route_web_socket("**/ws/term/**", pane_socket)
    page.route_web_socket("**/ws/presence?*", lambda _: None)
    bootstrap = {
        "sessionToken": "stub-session", "replayBoundary": True, "catalog": [],
        "panes": [
            {"id": "claude", "title": "Claude (Orchestrator)", "status": "running", "role": "agent"},
            {"id": "other", "title": "Other pane", "status": "running", "role": "agent"},
        ],
        "settings": {
            "theme": "dark", "workspaces": [{"id": "workspace", "name": "Workspace", "layout": {
                "claude": {"x": 0, "y": 0, "w": 12, "h": 6},
                "other": {"x": 0, "y": 6, "w": 12, "h": 6},
            }}],
        },
    }
    page.route("**/api/**", lambda route: route.fulfill(json={
        "/api/bootstrap": bootstrap, "/api/ws-ticket": {"ticket": "stub-ticket"},
    }.get(route.request.url.removeprefix(base_url), {})))
    page.goto(base_url + "/static/index.html", wait_until="networkidle")
    pane = page.locator('[data-pane="claude"]')
    badge = pane.locator(".quota-pause")
    other_badge = page.locator('[data-pane="other"] .quota-pause')
    expect(badge).to_be_hidden()
    expect(other_badge).to_be_hidden()
    sockets["claude"].send(json.dumps({"quotaPause": PAUSE}))
    expect(badge).to_have_text("⚠ Quota paused · 4:10am")
    expect(other_badge).to_be_hidden()
    badge.focus()
    tooltip = page.locator(".floating-tooltip")
    expect(tooltip).to_be_visible()
    expect(tooltip).to_have_text(
        "Quota paused · retries ~4:10am · Usage limit reached. Monthly spend limit also reached.",
    )
    page.screenshot(path=output / "job246-quota-paused-tooltip.png")
    sockets["claude"].send(json.dumps({"quotaPause": RECOVERY}))
    expect(badge).to_be_hidden()
    expect(other_badge).to_be_hidden()
    expect(tooltip).to_be_hidden()
    page.screenshot(path=output / "job246-quota-recovered.png")
    sockets["claude"].send(json.dumps({"quotaPause": PAUSE | {"retry_at": None}}))
    expect(badge).to_have_text("⚠ Quota paused")
    page.screenshot(path=output / "job246-quota-paused-unknown-retry.png")
    assert not input_frames, input_frames
    assert not errors, errors


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(ROOT)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER"))
            page = browser.new_page(viewport={"width": 1100, "height": 650}, timezone_id="America/Los_Angeles")
            check_badge(page, f"http://127.0.0.1:{server.server_port}", directory)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    print("PASS: pane-scoped pause, focus tooltip, unknown retry, recovery and no terminal input")
