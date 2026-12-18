"""Run python -m tests.browser_restart_notice with an optional sibling aiChat checkout."""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser_fixture import serve_browser_files

ROOT = Path(__file__).resolve().parents[1]


def check(browser, root, chat):
    page = browser.new_page(viewport={"width": 840, "height": 600})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    sockets = []
    if chat:
        sys.path.insert(0, str(root / "tests/browser"))
        from side_panels import mock_chat_routes
        mock_chat_routes(page, lambda ws: sockets.append(ws))
    else:
        bootstrap = {"sessionToken": "fixture", "panes": [], "settings": {
            "theme": "system", "fontSize": 14, "scrollback": 5000,
            "workspaces": [{"id": "empty", "name": "Empty", "layout": {}}],
        }}
        page.route("**/api/bootstrap", lambda route: route.fulfill(json=bootstrap))
        page.route("**/api/heartbeat", lambda route: route.fulfill(json={}))
        page.route("**/api/settings", lambda route: route.fulfill(json={"ok": True}))
        page.route("**/api/ws-ticket", lambda route: route.fulfill(json={"ticket": "test"}))
        page.route_web_socket(re.compile(r"/ws/presence"), lambda ws: sockets.append(ws))
    with serve_browser_files(root) as url:
        page.goto(url + "/static/index.html", wait_until="networkidle")
        banner = page.locator("#restart-banner")
        expect(banner).to_be_hidden()
        assert sockets, errors
        name = "aiChat" if chat else "TermGrid"
        for seconds in range(5, 0, -1):
            sockets[0].send(json.dumps({"type": "restart_countdown", "title": name, "seconds": seconds}))
            suffix = "second" if seconds == 1 else "seconds"
            expect(banner).to_be_visible()
            expect(banner).to_contain_text(f"restarting in {seconds} {suffix}")
            rect = banner.bounding_box()
            assert rect["y"] == 0 and rect["width"] == 840, rect
        expect(banner).to_be_hidden(timeout=2500)
        if not chat:
            page.set_viewport_size({"width": 320, "height": 600})
            page.evaluate("() => document.body.appendChild(document.createElement('dialog')).showModal()")
            sockets[0].send(json.dumps({"type": "restart_countdown", "paneId": "p1",
                                        "title": "<b>Engineer</b>" * 4, "seconds": 5}))
            expect(banner).to_contain_text("Pane “<b>Engineer")
            assert not banner.locator("b").count()
            assert banner.evaluate("el => el.scrollWidth === el.clientWidth && el.matches(':popover-open')")
        assert not errors, errors
        page.close()
        print("PASS", name)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        check(browser, ROOT, False)
        if "--chat" in sys.argv:
            check(browser, ROOT.parent / "aiChat", True)
        browser.close()
