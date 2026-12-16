"""Exercise the pane editor and notice stack in headless Chromium."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from threading import Thread
import unittest

from tests._test_paths import ROOT


class StaticHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.path = "/static/index.html"
        super().do_GET()

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_PANE_EDITOR") == "1", "opt-in isolated Chromium test")
class PaneEditorBrowserTest(unittest.TestCase):
    def test_job_title_forms_and_notice_escape_priority(self):
        from playwright.sync_api import expect, sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), partial(StaticHandler, directory=ROOT)) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as driver:
                    browser = driver.chromium.launch(headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER"))
                    try:
                        page = browser.new_page(viewport={"width": 1100, "height": 850})
                        page.set_default_timeout(5000)
                        self.check_editor(page, expect, f"http://127.0.0.1:{server.server_port}")
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                worker.join(timeout=3)

    def check_editor(self, page, expect, url):
        def service_recipe(recipe_id, label, titles=None):
            item = {"id": recipe_id, "label": label, "kind": "pane", "usesPaneName": True}
            return item if titles is None else item | {"usesJobTitle": True, "jobTitles": titles}

        catalog = [
            service_recipe("worker", "Worker", ["Builder", "QA", "Support"]),
            service_recipe("other-worker", "Test worker", ["Builder", "QA"]),
            service_recipe("leader", "Lead", ["Architect"]),
            service_recipe("empty", "Empty", []),
            service_recipe("plain", "Plain"),
            {"id": "powershell", "label": "PowerShell", "kind": "shell", "configurable": True},
        ]
        panes = [
            {"id": "repair", "title": "Codex2", "template": "leader", "role": "agent", "status": "stopped"},
            {"id": "current", "title": "Current", "template": "worker", "job_title": "Support",
             "role": "agent", "status": "running"},
        ]
        space = {"id": "work", "name": "Workers", "layout": {
            "repair": {"x": 0, "y": 0, "w": 6, "h": 12}, "current": {"x": 6, "y": 0, "w": 6, "h": 12},
        }}
        settings = {
            "theme": "dark", "activeWorkspaceId": "work", "workspaces": [space], "confirmExit": False,
            "multilinePasteGuard": True,
        }
        requests = []
        pending = []

        def route_api(route):
            method = route.request.method
            path = route.request.url.split("/api/", 1)[1]
            if path == "bootstrap":
                route.fulfill(json={
                    "settings": settings, "catalog": catalog, "panes": panes,
                    "sessionToken": "fixture", "revision": "fixture", "defaultCwd": "C:/Fixture",
                })
            elif path == "ws-ticket":
                route.fulfill(json={"ticket": "fixture"})
            elif path == "settings":
                route.fulfill(json={"settings": route.request.post_data_json["settings"], "revision": "fixture"})
            elif (method, path) in {("POST", "panes"), ("PUT", "panes/repair")}:
                requests.append(route.request.post_data_json)
                pending.append(route)
            else:
                route.fulfill(json={"ok": True})

        page.route("**/api/**", route_api)
        def route_socket(connection):
            if connection.url.split("?", 1)[0].endswith("/term/current"):
                connection.send('{"inputOwner":true,"replayEnd":true}')

        page.route_web_socket("**/ws/**", route_socket)
        script_errors = []
        page.on("pageerror", lambda error: script_errors.append(str(error)))
        page.goto(url)
        dialog = page.locator("dialog")
        title = dialog.get_by_label("Job title", exact=True)
        confirm = dialog.locator('button[value="confirm"]')
        name = dialog.get_by_label("Pane name")
        page.get_by_role("button", name="Add pane", exact=True).click()
        dialog.get_by_role("radio", name="Worker", exact=True).click()
        expect(title).to_have_value("Builder")
        self.assertEqual(["", "Builder", "QA", "Support"], title.locator("option").evaluate_all(
            "(options) => options.map(option => option.value)",
        ))
        expect(title).to_have_attribute("aria-required", "true")
        expect(dialog.locator(".agent-preview")).to_contain_text("Passes pane name · Builder")
        name.focus()
        name.press("Tab")
        expect(title).to_be_focused()
        self.screenshot(page, "add-pane")
        title.evaluate("select => { select.value = ''; select.dispatchEvent(new Event('change')); }")
        expect(confirm).to_be_disabled()
        name.press("Enter")
        expect(title).to_be_focused()
        expect(title).to_have_attribute("aria-invalid", "true")
        expect(dialog.get_by_text("Select a job title.", exact=True)).to_be_visible()
        self.screenshot(page, "required-title")
        title.select_option("QA")
        dialog.get_by_role("radio", name="Test worker").click()
        expect(title).to_have_value("QA")
        dialog.get_by_role("radio", name="Lead").click()
        expect(title).to_have_value("Architect")
        name.fill("Draft name")
        dialog.get_by_role("radio", name="Empty").click()
        expect(title).to_be_disabled()
        expect(title.locator("option")).to_have_text("No job titles available")
        expect(dialog.get_by_text("No pane using this template", exact=False)).to_be_visible()
        expect(confirm).to_be_disabled()
        expect(name).to_have_value("Draft name")
        expect(name).to_be_editable()
        name.focus()
        self.screenshot(page, "empty-state")

        dialog.get_by_role("radio", name="Plain").click()
        expect(title).to_have_count(0)
        expect(confirm).to_be_enabled()
        dialog.get_by_role("button", name="Create PowerShell pane").click()
        expect(dialog.get_by_text("Add terminal pane")).to_be_visible()
        expect(title).to_have_count(0)
        page.keyboard.press("Escape")

        repair = page.locator('[data-pane="repair"]')
        repair.get_by_role("button", name="Configure pane").click()
        expect(title).to_have_value("")
        expect(title).to_have_attribute("aria-invalid", "true")
        expect(dialog.get_by_text("This pane is missing a required job title. Select one to save.")).to_be_visible()
        expect(confirm).to_be_disabled()
        self.screenshot(page, "configure-repair")
        title.select_option("Architect")
        expect(title).not_to_have_attribute("aria-invalid", "true")
        expect(confirm).to_be_enabled()

        def check_pending_save():
            expect(confirm).to_be_disabled()
            expect(name).to_be_disabled()
            expect(title).to_be_disabled()
            expect(dialog.get_by_role("button", name="Cancel", exact=True)).to_be_disabled()
            expect(dialog).to_be_visible()
            self.assertEqual(1, len(pending))
            return pending.pop()

        confirm.click()
        save = check_pending_save()
        page.keyboard.press("Escape")
        expect(dialog).to_be_visible()
        save.fulfill(json={
            "pane": panes[0] | {"job_title": requests[-1]["job_title"]},
            "settings": settings, "revision": "fixture",
        })
        expect(dialog).not_to_be_visible()
        self.assertEqual("Architect", requests[-1]["job_title"])
        page.locator('[data-pane="current"]').get_by_role("button", name="Configure pane").click()
        expect(title).to_have_value("Support")
        page.keyboard.press("Escape")

        page.get_by_role("button", name="Add pane", exact=True).click()
        dialog.get_by_role("radio", name="Worker", exact=True).click()
        name.fill("Keep this draft")
        title.select_option("QA")
        terminal = page.locator('[data-pane="current"] .xterm')
        terminal.evaluate(r'''element => {
            const data = new DataTransfer();
            data.setData('text/plain', 'one\ntwo');
            element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
        }''')
        warning = page.locator('.notice[data-kind="warning"]')
        expect(warning).to_contain_text("Close the open dialog before pasting multiple lines.")
        name.press("Enter")
        expect(dialog.get_by_role("button", name="Create PowerShell pane")).to_be_disabled()
        check_pending_save().fulfill(status=400, json={"detail": "Fixture save error."})
        expect(name).to_be_editable()
        expect(name).to_be_focused()
        expect(title).to_be_enabled()
        expect(confirm).to_be_enabled()
        errors = page.locator('.notice[role="alert"]')
        expect(errors).to_have_count(1)
        latest = errors.last.get_by_role("button", name="Dismiss message")
        expect(latest).to_have_attribute("data-tooltip", "Dismiss (Esc)")
        self.assertTrue(latest.evaluate("""button => {
            const box = button.getBoundingClientRect();
            return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === button;
        }"""))
        latest.focus()
        expect(latest).to_be_focused()
        self.screenshot(page, "escape-stacked")
        page.keyboard.press("Escape")
        expect(errors).to_have_count(0)
        expect(warning).to_be_visible()
        expect(name).to_be_focused()
        expect(name).to_have_value("Keep this draft")
        expect(title).to_have_value("QA")
        self.screenshot(page, "escape-first")
        page.keyboard.press("Escape")
        expect(warning).to_have_count(0)
        expect(dialog).to_be_visible()
        self.screenshot(page, "escape-second")
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        self.assertEqual("QA", requests[-1]["job_title"])
        repair.get_by_role("button", name="Maximize or restore").click()
        self.assertTrue(repair.evaluate("node => node.classList.contains('maximized')"))
        page.keyboard.press("Escape")
        self.assertFalse(repair.evaluate("node => node.classList.contains('maximized')"))
        self.assertEqual([], script_errors)

    @staticmethod
    def screenshot(page, state):
        folder = os.environ.get("TERMGRID_PANE_EDITOR_SCREENSHOTS")
        if folder:
            page.screenshot(path=str(Path(folder) / f"job290-{state}.png"), animations="disabled")
