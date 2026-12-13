"""Exercise browser layout write ordering and conflict recovery headlessly."""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check_layout_writes(browser, url):
    revision = 1
    settings = {
        "confirmExit": False,
        "theme": "system",
        "activeWorkspaceId": "one",
        "workspaces": [{"id": "one", "name": "Original", "layout": {}}],
    }
    writes = []
    panes = []
    starts = []
    catalog = [
        {"id": "manual", "label": "Manual fixture", "kind": "pane", "autoStart": False},
        {"id": "ready", "label": "Automatic fixture", "kind": "pane", "autoStart": True, "usesPaneName": True},
        {"id": "shell-fixture", "label": "Fixture shell", "kind": "shell", "configurable": True},
        {"id": "custom-fixture", "label": "Other", "kind": "shell", "configurable": True, "other": True},
    ]

    def handle_api(route):
        nonlocal revision, settings
        path = route.request.url.rsplit("/api/", 1)[-1]
        if path == "bootstrap":
            route.fulfill(json={"sessionToken": "test", "settings": settings, "panes": panes, "catalog": catalog, "revision": str(revision)})
        elif path == "settings":
            body = route.request.post_data_json
            writes.append(body)
            if body["revision"] != str(revision):
                route.fulfill(status=409, json={"detail": {
                    "code": "layout_conflict", "message": "The layout changed.",
                }})
                return
            if body["settings"]["workspaces"][0]["name"] == "Rejected by validation":
                route.fulfill(status=400, json={"detail": "Invalid layout."})
                return
            settings = body["settings"]
            revision += 1
            route.fulfill(json={"settings": settings, "revision": str(revision)})
        elif path == "panes":
            body = route.request.post_data_json
            assert body["revision"] == str(revision)
            assert body["workspaceId"] == "one"
            pane = {"id": body["template"], "template": body["template"], "title": body["name"], "status": "stopped"}
            panes.append(pane)
            settings["workspaces"][0]["layout"][pane["id"]] = {"x": 0, "y": len(panes) - 1, "w": 12, "h": 1}
            revision += 1
            route.fulfill(json={"pane": pane, "settings": settings, "revision": str(revision)})
        elif path.endswith("/start"):
            pane_id = path.split("/")[1]
            starts.append(pane_id)
            pane = next(item for item in panes if item["id"] == pane_id)
            pane["status"] = "running"
            route.fulfill(json={"pane": pane})
        else:
            route.fulfill(json={"ticket": "test"})

    context = browser.new_context()
    context.route("**/api/**", handle_api)
    context.route_web_socket(re.compile(r"/ws/"), lambda _: None)
    first, stale = context.new_page(), context.new_page()
    for page in (first, stale):
        page.goto(url)
        expect(page.get_by_role("button", name="Original")).to_be_visible()
    assert writes == [], "Bootstrap must not write the layout"

    def rename(page, name):
        page.locator('.tab[aria-selected="true"]').press("F2")
        field = page.get_by_role("textbox", name="Tab name")
        field.fill(name)
        field.press("Enter")

    with first.expect_response(lambda response: response.url.endswith("/api/settings")
                               and response.request.post_data_json["revision"] == "2"):
        rename(first, "Saved by first tab")
        rename(first, "Saved again")
    expect(first.get_by_role("button", name="Saved again")).to_be_visible()
    assert [write["revision"] for write in writes] == ["1", "2"]
    assert settings["workspaces"][0]["name"] == "Saved again"

    rename(stale, "Rejected stale edit")
    expect(stale.get_by_role("status")).to_contain_text("The layout changed. Reload this page to get the current layout.")
    expect(stale.get_by_role("button", name="Original")).to_be_visible()
    rename(stale, "Still stale")
    expect(stale.get_by_role("button", name="Original")).to_be_visible()
    assert [write["revision"] for write in writes] == ["1", "2", "1"]
    assert settings["workspaces"][0]["name"] == "Saved again"
    stale.reload()
    expect(stale.get_by_role("button", name="Saved again")).to_be_visible()
    rename(stale, "Rejected by validation")
    expect(stale.get_by_role("status")).to_contain_text("Invalid layout.")
    expect(stale.get_by_role("button", name="Saved again")).to_be_visible()
    with stale.expect_response(lambda response: response.url.endswith("/api/settings") and response.ok):
        rename(stale, "Saved after rejection")
    assert [write["revision"] for write in writes[-2:]] == ["3", "3"]
    assert settings["workspaces"][0]["name"] == "Saved after rejection"

    stale.get_by_role("button", name="Add pane", exact=True).click()
    dialog = stale.get_by_role("dialog")
    expect(dialog.get_by_role("button", name="Create Fixture shell pane")).to_be_visible()
    expect(dialog.get_by_role("button", name="Create Other pane")).to_be_visible()
    services = dialog.get_by_role("radiogroup", name="Services")
    expect(services.get_by_role("radio")).to_have_count(2)
    services.get_by_role("radio", name="Manual fixture").click()
    expect(dialog.locator(".agent-preview")).to_have_text("manual · Manual start")
    expect(stale.get_by_role("button", name="Create", exact=True)).to_be_enabled()
    stale.get_by_role("textbox", name="Pane name").fill("Big Bird 1")
    stale.get_by_role("textbox", name="Pane name").press("Enter")
    expect(stale.locator('[data-pane="manual"] .tile-title')).to_have_text("Big Bird 1")
    expect(stale.locator('[data-pane="manual"] .tile-status')).to_have_attribute("data-status", "stopped")
    assert starts == []

    stale.get_by_role("button", name="Add pane", exact=True).click()
    stale.get_by_role("radio", name="Automatic fixture").click()
    expect(stale.locator(".agent-preview")).to_have_text("ready · Auto-start · Passes pane name")
    stale.get_by_role("textbox", name="Pane name").fill("big bird 1")
    expect(stale.get_by_role("button", name="Create & start")).to_be_disabled()
    stale.get_by_role("textbox", name="Pane name").fill("Automatic Pane 2")
    stale.get_by_role("button", name="Create & start").click()
    expect(stale.locator('[data-pane="ready"] .tile-status')).to_have_attribute("data-status", "running")
    assert starts == ["ready"]
    context.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with BrowserTestServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(root))) as server:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(server.serve_forever)
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None)
                    check_layout_writes(browser, f"http://127.0.0.1:{server.server_port}/static/index.html")
                    browser.close()
            finally:
                server.shutdown()
    print("PASS: revision checks, validation recovery, catalog choices, and manual/automatic pane creation")
