"""Drive the real managed pane with a synthetic authenticated WebSocket peer."""

import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def verify(page, origin):
    peers, commands, errors = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    pane = dict(id="test", title="Test", role="agent", status="running", managedAgent="claude")
    layout = {"test": {"x": 0, "y": 0, "w": 12, "h": 12}}
    bootstrap = dict(
        sessionToken="test",
        catalog=[],
        replayBoundary=True,
        panes=[pane],
        settings={"workspaces": [{"id": "workspace", "name": "Demo", "layout": layout}]},
    )
    page.route(
        "**/api/**",
        lambda route: route.fulfill(json=bootstrap if "/bootstrap" in route.request.url else {"ticket": "test"}),
    )

    def connect(peer):
        peers.append(peer)
        peer.on_message(lambda message: commands.append(json.loads(message) if isinstance(message, str) else message))
        peer.send(json.dumps({"inputOwner": False, "replayEnd": True}))

    page.route_web_socket("**/ws/term/**", connect)
    page.route_web_socket("**/ws/presence?*", lambda _: None)
    page.goto(origin + "/static/index.html", wait_until="networkidle")
    view = page.locator(".managed-view")
    state = dict(version=1, generation="gen", revision=4, state="idle", provider="claude", messages=[], requests=[])
    peer = peers[0]
    peer.send(json.dumps({"managed": state}))
    expect(view.locator("strong")).to_have_text("Idle")
    expect(view.get_by_text("Send", exact=True)).to_be_disabled()
    view.get_by_text("Take control").click()
    peer.send(json.dumps({"inputOwner": True}))
    field = view.get_by_label("Message agent")
    field.fill("test")
    view.get_by_text("Send", exact=True).click()
    expect(field).to_be_disabled()
    page.wait_for_timeout(100)
    cmd = next(c["managed"] for c in commands if isinstance(c, dict) and "managed" in c)
    assert cmd["text"] == "test" and cmd["generation"] == "gen" and cmd["revision"] == 4
    state.update(
        state="working",
        revision=5,
        needsInput=True,
        messages=[
            {"role": "user", "source": "terminal", "text": "Same prompt"},
            {"role": "user", "source": "aichat", "text": "Same prompt"},
            {"role": "agent", "text": "<img src=x onerror=alert(1)>"},
        ],
        requests=[
            {"id": "req", "kind": "approval", "detail": "Read synthetic fixture", "choices": ["Allow once", "Deny"]}
        ],
    )
    peer.send(json.dumps({"managed": state, "managedResult": "queued"}))
    expect(view.locator("strong")).to_have_text("Blocked on You")
    expect(view.locator("article b")).to_have_text(["You", "aiChat", "claude"])
    expect(view.locator("img")).to_have_count(0)
    peer.send(json.dumps({"inputOwner": False}))
    expect(view.get_by_text("Deny")).to_be_disabled()
    peer.send(json.dumps({"inputOwner": True}))
    view.get_by_text("Deny").click()
    page.wait_for_timeout(100)
    assert any(isinstance(c, dict) and c.get("managed", {}).get("answer") == "Deny" for c in commands)
    assert not any(isinstance(c, bytes) for c in commands)
    assert not errors, errors


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root / "static"))
    ) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER")
                )
                page = browser.new_page(viewport={"width": 850, "height": 530})
                page.route(
                    "**/static/**", lambda route: route.continue_(url=route.request.url.replace("/static/", "/"))
                )
                verify(page, f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
