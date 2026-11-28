"""Exercise browser layout write ordering and conflict recovery headlessly."""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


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

    def handle_api(route):
        nonlocal revision, settings
        path = route.request.url.rsplit("/api/", 1)[-1]
        if path == "bootstrap":
            route.fulfill(json={"sessionToken": "test", "settings": settings, "panes": [], "catalog": [], "revision": str(revision)})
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
    context.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(root))) as server:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(server.serve_forever)
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None)
                    check_layout_writes(browser, f"http://127.0.0.1:{server.server_port}/static/index.html")
                    browser.close()
            finally:
                server.shutdown()
    print("PASS: serialized layout writes, stale-tab rollback, reload, and validation recovery")
