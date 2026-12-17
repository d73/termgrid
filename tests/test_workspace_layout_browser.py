"""Verify workspace layout styles in Chromium with a real Windows terminal."""

import json
import os
import re
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from tests._test_paths import TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_CONPTY") == "1", "opt-in Windows ConPTY test")
class WorkspaceLayoutBrowserTest(unittest.TestCase):
    def test_layout_styles_and_live_terminal(self):
        from playwright.sync_api import sync_playwright

        with RetryTemporaryDirectory(prefix="termgrid-workspace-layout-", dir=TEMP) as tmp:
            directory = Path(tmp)
            app = isolated_app(directory)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            layout = write_layout(directory, [
                {"workspace": "Tools", "panes": [{"template": "terminal", "names": list("ABCDE")}],
                 "layout": {pane: {"x": index * 3, "y": 0, "w": 3, "h": 7}
                            for index, pane in enumerate("DCBA")} | {"E": {"x": 0, "y": 7, "w": 12, "h": 5}}},
                {"workspace": "Notes", "panes": [], "layoutStyle": "rows", "minRowHeightPx": 180},
            ], recipes={"terminal": {"executable": os.environ["COMSPEC"], "args": ["/Q", "/K"],
                                     "cwd": tmp, "autoStart": False, "ptyBridge": True}},
                settings={"confirmExit": False, "theme": "dark"}, keep_running=True, port=port)
            base = f"http://127.0.0.1:{port}"
            server = subprocess.Popen(
                [sys.executable, "-B", "-m", "backend.service"], cwd=app,
                env=os.environ | {"TERMGRID_INSTANCE_CONFIG": str(layout)},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            control_path = app / "logs" / "runtime" / "generic" / f".termgrid-control-{port}.json"
            try:
                deadline = time.monotonic() + 15
                while not control_path.is_file():
                    if server.poll() is not None or time.monotonic() >= deadline:
                        self.fail("Isolated TermGrid did not start")
                    time.sleep(0.1)
                token = json.loads(control_path.read_text(encoding="utf-8"))["token"]

                def control(path, data=None):
                    request = Request(base + "/api/control/" + path, data=data,
                                      headers={"X-Control-Token": token, "Content-Type": "application/json"})
                    with urlopen(request, timeout=2) as response:
                        return json.load(response)

                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
                    )
                    try:
                        self.check_layout(browser, base, layout, control)
                    finally:
                        browser.close()
                control("stop?force=true", b"{}")
                self.assertEqual(server.wait(timeout=10), 0)
            finally:
                if server.poll() is None:
                    server.kill()
                    server.wait(timeout=5)

    def check_layout(self, browser, base, layout, control):
        from playwright.sync_api import expect

        page = browser.new_page(viewport={"width": 1280, "height": 800},
                                permissions=["clipboard-read", "clipboard-write"])
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base)
        grid = page.locator(".grid")
        tools = page.get_by_role("button", name="Tools", exact=True)
        notes = page.get_by_role("button", name="Notes", exact=True)
        auto = page.get_by_role("radio", name="Auto-retile")
        columns = page.get_by_role("radio", name="Columns")
        rows = page.get_by_role("radio", name="Rows")
        retile = page.locator('[data-action="retile"]')
        minimums = page.get_by_role("button", name="Workspace minimum pane sizes")
        save = page.get_by_role("button", name="Save", exact=True)
        expect(auto).to_be_checked()

        def pane(pane_id):
            return grid.locator(f'[data-pane="{pane_id}"]')

        def move(source, destination):
            head = pane(source).locator(".tile-head").bounding_box()
            target = destination.bounding_box()
            page.mouse.move(head["x"] + 22, head["y"] + 12)
            page.mouse.down()
            page.mouse.move(target["x"] + 16, target["y"] + 12, steps=12)
            page.mouse.up()

        def geometry(style, count, overflow, minimum):
            expect(grid).to_have_attribute("data-layout-style", style)
            expect(grid.locator(".tile")).to_have_count(count)
            expect(grid).to_have_css("--slot-min", f"{minimum if count else 0}px")
            sizes = grid.evaluate("""(grid) => ({
                viewport: [grid.clientWidth, grid.clientHeight],
                overflow: [grid.scrollWidth > grid.clientWidth, grid.scrollHeight > grid.clientHeight],
                slots: [...grid.querySelectorAll('.tile')].map(tile => {
                    const {x, y, width, height} = tile.getBoundingClientRect();
                    return [[x, y], [width, height]];
                }),
            })""")
            axis = int(style == "rows")
            self.assertEqual(sizes["overflow"], [overflow and axis == 0, overflow and axis == 1])
            if count:
                gap = 8 * (count - 1)
                padding = [20, 18]
                expected = max(minimum, (sizes["viewport"][axis] - padding[axis] - gap) / count)
                slots = sorted(sizes["slots"], key=lambda slot: slot[0][axis])
                for index, (position, dimension) in enumerate(slots):
                    self.assertAlmostEqual(dimension[axis], expected, delta=1)
                    cross_axis = 1 - axis
                    cross_size = sizes["viewport"][cross_axis] - padding[cross_axis]
                    self.assertAlmostEqual(dimension[cross_axis], cross_size, delta=1)
                    self.assertAlmostEqual(position[axis] - slots[0][0][axis], index * (expected + 8), delta=1)

        terminal = pane("D").locator(".xterm")
        pane("D").get_by_role("button", name="Start pane").click()
        expect(pane("D").get_by_role("img", name="running")).to_be_visible()
        expect(pane("D").locator(".read-only")).to_be_hidden()
        storage = control("panes/D")
        self.assertTrue(storage["running"])
        terminal.locator("textarea").focus()
        page.keyboard.type("echo %COMSPEC%")
        page.keyboard.press("Enter")

        def expect_command_output():
            deadline = time.monotonic() + 5
            page.evaluate("navigator.clipboard.writeText('')")
            while time.monotonic() < deadline:
                pane("D").get_by_role("button", name="Copy output").click()
                output = page.evaluate("navigator.clipboard.readText()")
                if re.search(r"^\s*[A-Z]:[^\n]*cmd\.exe\s*$", output, flags=re.I | re.M):
                    return
            self.fail("The terminal did not copy the command output")

        expect_command_output()
        terminal.evaluate("(element) => element.dataset.continuity = 'original'")

        auto.press("ArrowRight")
        expect(columns).to_be_focused()
        expect(columns).to_be_checked()
        geometry("columns", 5, True, 360)
        expect(pane("D").locator(".resize-e")).to_be_hidden()
        expect(retile).to_have_attribute("aria-disabled", "true")
        page.keyboard.press("Alt+Shift+R")
        expect(page.locator(".notice")).to_contain_text("Switch to Auto-retile first")
        self.assertEqual(pane("D").evaluate("(e) => e.style.gridColumn"), "1")
        pane("D").locator(".tile-head").press("Alt+ArrowRight")
        expect(pane("D").locator(".tile-head")).to_be_focused()
        self.assertEqual(pane("D").evaluate("(e) => e.style.gridColumn"), "2")
        move("D", pane("C"))
        self.assertEqual(pane("D").evaluate("(e) => e.style.gridColumn"), "1")
        auto.click()
        self.assertEqual(pane("D").evaluate("(e) => [e.style.gridColumn, e.style.gridRow]"),
                         ["1 / span 3", "1 / span 7"])

        rows.click()
        geometry("rows", 5, True, 220)
        pane("D").get_by_role("button", name="Maximize or restore").click()
        expect(pane("D")).to_have_class("tile maximized")
        pane("D").get_by_role("button", name="Maximize or restore").click()
        columns.click()
        expect(terminal).to_have_attribute("data-continuity", "original")
        expect_command_output()
        self.assertEqual(control("panes/D"), storage)

        if screenshot := os.environ.get("TERMGRID_WORKSPACE_LAYOUT_SCREENSHOT"):
            page.screenshot(path=Path(screenshot).with_stem(Path(screenshot).stem + "-controls"))
        minimums.click()
        width = page.locator("#minColumnWidthPx")
        height = page.locator("#minRowHeightPx")
        expect(width).to_have_value("360")
        expect(height).to_have_value("220")
        if screenshot:
            page.screenshot(path=screenshot)
        width.fill("0")
        save.click()
        expect(width).to_have_attribute("aria-invalid", "true")
        width.fill("180")
        height.fill("260")
        save.click()
        geometry("columns", 5, False, 180)
        rows.click()
        geometry("rows", 5, True, 260)
        notes.click()
        geometry("rows", 0, False, 180)
        tools.click()
        columns.click()
        move("D", notes)
        move("C", notes)
        geometry("columns", 3, False, 180)
        notes.click()
        geometry("rows", 2, False, 180)
        pane("C").get_by_role("button", name="Close pane").click()
        page.get_by_role("button", name="Confirm", exact=True).click()
        geometry("rows", 1, False, 180)
        page.get_by_role("button", name="Add pane", exact=True).click()
        page.get_by_role("radio", name="terminal").click()
        page.get_by_role("textbox", name="Pane name").fill("Newnote")
        page.get_by_role("button", name="Create", exact=True).click()
        geometry("rows", 2, False, 180)

        tools.click()
        minimums.click()
        page.get_by_role("button", name="Reset min column width to 360 px").click()
        expect(width).to_have_value("360")
        expect(height).to_have_value("260")
        with page.expect_response(lambda response: response.url.endswith("/api/settings")
                                  and response.ok
                                  and "minColumnWidthPx" not in
                                  response.request.post_data_json["settings"]["workspaces"][0]):
            save.click()
        geometry("columns", 3, False, 360)
        page.reload()
        geometry("columns", 3, False, 360)
        notes.click()
        geometry("rows", 2, False, 180)
        self.assertEqual(control("panes/D"), storage)
        self.assertIn("// Keep this layout note.", layout.read_text(encoding="utf-8"))
        self.assertFalse(errors)
