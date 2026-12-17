"""Drive the real managed pane with a synthetic authenticated WebSocket peer."""

import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from backend.agent_runtime.session import Fake, Session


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
    peer = wait_for_peer(page, peers, 0)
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
        capabilities=["steer"],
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
    expect(view.get_by_role("button", name="Steer")).to_be_disabled()
    expect(view.locator("article b")).to_have_text(["You", "aiChat", "claude"])
    expect(view.locator("img")).to_have_count(0)
    peer.send(json.dumps({"inputOwner": False}))
    expect(view.get_by_text("Deny")).to_be_disabled()
    peer.send(json.dumps({"inputOwner": True}))
    view.get_by_text("Deny").click()
    page.wait_for_timeout(100)
    assert any(isinstance(c, dict) and c.get("managed", {}).get("answer") == "Deny" for c in commands)
    assert not any(isinstance(c, bytes) for c in commands)
    state.update(revision=6, needsInput=False, requests=[])
    peer.send(json.dumps({"managed": state, "managedResult": "queued"}))
    expect(view.get_by_role("button", name="Steer")).to_be_enabled()
    expect(view.get_by_role("button", name="Queue", exact=True)).to_be_enabled()
    field.fill("change direction")
    field.press("Control+Enter")
    expect(field).to_be_disabled()
    page.wait_for_timeout(100)
    assert commands[-1]["managed"]["action"] == "steer"
    verify_queue(page, view, peers, commands)
    assert not errors, errors


def wait_for_peer(page, peers, index):
    for _ in range(100):
        if len(peers) > index:
            return peers[index]
        page.wait_for_timeout(50)
    raise AssertionError("Managed WebSocket did not connect")


def verify_queue(page, view, peers, commands):
    peer = peers[-1]

    session = Session("followups", "codex", Fake())
    session.event("ready", "s")
    session.command(dict(version=1, generation="followups", revision=1, id="first", action="send", text="Check tests"))
    session.event("text", "Running the tests.")

    def refresh(result=None):
        peer.send(json.dumps({"managed": session.snapshot(), "managedResult": result}))

    def accept(action):
        for _ in range(100):
            if commands and commands[-1].get("managed", {}).get("action") == action:
                break
            page.wait_for_timeout(10)
        command = commands.pop()["managed"]
        assert command["action"] == action
        assert session.command(command) == "queued"
        refresh("queued")

    def button(name):
        return view.get_by_role("button", name=name, exact=True)

    refresh("queued")
    field = view.get_by_label("Message agent")
    expect(button("Queue")).to_be_enabled()
    field.fill("Run node tests next.")
    field.press("Control+Enter")
    accept("queue")
    expect(field).to_have_value("")
    field.fill("Then summarize results.")
    button("Queue").click()
    accept("queue")
    expect(view.locator(".queue-box li")).to_have_count(2)
    expect(field).to_have_value("")
    previous = len(peers)
    page.reload(wait_until="networkidle")
    peer = wait_for_peer(page, peers, previous)
    refresh()
    expect(view.locator(".queue-box li")).to_have_count(2)
    expect(button("Edit follow-up 1")).to_be_disabled()
    expect(button("Clear all")).to_be_disabled()
    expect(field).to_be_disabled()
    view.evaluate("(el) => { el.style.width = '340px'; }")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Take control").click()
    peer.send(json.dumps({"inputOwner": True}))
    field.fill("Unsaved draft")
    page.once("dialog", lambda dialog: dialog.dismiss())
    button("Edit follow-up 2").click()
    expect(field).to_have_value("Unsaved draft")
    page.once("dialog", lambda dialog: dialog.accept())
    button("Edit follow-up 2").click()
    accept("queue_remove")
    expect(field).to_have_value("Then summarize results.")
    expect(field).to_be_focused()
    button("Queue").click()
    accept("queue")
    button("Interrupt").click()
    accept("interrupt")
    session.event("end", "cancelled")
    refresh()
    expect(view.locator(".queue-box header span")).to_have_text("Paused after interrupt (2)")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Send next").click()
    accept("send_next")
    expect(view.locator(".queue-box li")).to_have_count(1)
    assert session.messages[-1]["text"] == "Run node tests next."
    session.event("end", "failed")
    refresh()
    expect(view.locator(".queue-box header span")).to_have_text("Paused after error (1)")
    button("Discard all").click()
    accept("queue_clear")
    expect(view.locator(".queue-box")).to_be_hidden()
    expect(button("Send")).to_be_enabled()
    session.command(dict(version=1, generation="followups", revision=session.revision,
                         id="second", action="send", text="More tests"))
    for i in range(10):
        session.command(dict(version=1, generation="followups", revision=session.revision,
                             id=f"queue-{i}", action="queue", text="<img src=x> " + "x" * 500))
    refresh()
    expect(view.locator(".queue-box li")).to_have_count(10)
    expect(view.locator(".queue-box img")).to_have_count(0)
    expect(button("Queue")).to_be_disabled()
    assert view.locator(".queue-box").evaluate("(el) => el.offsetHeight <= 155 && el.scrollHeight > el.clientHeight")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Remove follow-up 10").click()
    accept("queue_remove")
    expect(button("Queue")).to_be_enabled()
    button("Clear all").click()
    accept("queue_clear")
    expect(view.locator(".queue-box")).to_be_hidden()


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
