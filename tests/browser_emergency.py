"""Check the real header with isolated HTTP and WebSocket fixtures."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check(page, url):
    tokens = {"room-3456": None}
    commands = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def emergency(route):
        if route.request.method == "POST":
            assert route.request.headers["x-termgrid-token"] == "operator"
            body = route.request.post_data_json
            commands.append(body["action"])
            if body["action"] == "stop":
                tokens["room-3456"] = "episode"
            else:
                assert body["tokens"] == tokens
                tokens["room-3456"] = None
        route.fulfill(json={"tokens": tokens})

    bootstrap = dict(sessionToken="operator", catalog=[], replayBoundary=True, panes=[], settingsDefaults={},
                     settings={"workspaces": [{"id": "demo", "name": "Demo", "layout": {}}]})
    page.route("**/api/**", lambda route: route.fulfill(json=bootstrap))
    page.route_web_socket("**/ws/presence?*", lambda _: None)
    page.route("**/api/emergency", emergency)
    page.goto(url + "/static/index.html", wait_until="networkidle")
    pill = page.locator("#emergency-stop")
    banner = page.locator("#emergency-bar")
    expect(pill).to_be_visible()
    pill.hover()
    assert "Emergency stop all agents (Esc ×5)" in pill.evaluate("el => getComputedStyle(el, '::after').content")
    for width in (1280, 650):
        page.set_viewport_size({"width": width, "height": 760})
        page.wait_for_timeout(150)
        assert abs(pill.bounding_box()["x"] + pill.bounding_box()["width"] / 2 - width / 2) < 2
        assert pill.evaluate("""el => {
            const r=el.getBoundingClientRect(); return document.elementFromPoint(r.x+30,r.y+15)===el
        }""")
    pill.click()
    expect(banner).to_contain_text("TEAM STOPPED")
    page.reload(wait_until="networkidle")
    expect(banner).to_be_visible()
    page.get_by_role("button", name="Resume Team").click()
    expect(banner).to_be_hidden()
    page.locator('[data-action="settings"]').click()
    page.locator('nav [data-section=terminal]').click()
    page.locator('#settings-brake').select_option('disabled')
    expect(pill).to_be_disabled()
    expect(pill).to_be_hidden()
    assert not page.locator("header.topbar").evaluate("el => el.classList.contains('brake-row')")
    for _ in range(5):
        page.keyboard.press("Escape")
    assert commands == ["stop", "resume"]
    page.locator('[data-action="settings"]').click()
    page.locator('nav [data-section=terminal]').click()
    page.locator('#settings-brake').select_option('hidden')
    page.locator('.dialog[open] button[value="confirm"]').click()
    expect(pill).to_be_hidden()
    for _ in range(6):
        page.keyboard.down("Escape")
    page.keyboard.up("Escape")
    page.wait_for_timeout(2100)
    assert commands == ["stop", "resume"]
    for _ in range(5):
        page.keyboard.press("Escape")
    expect(banner).to_be_visible()
    assert commands == ["stop", "resume", "stop"]
    assert not errors, errors


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                check(browser.new_page(), f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
    print("PASS: emergency controls, repeat rejection, keyboard, resume and reload")
