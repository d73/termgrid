"""Headless pointer drag integration on the mock transport."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
            args=["--disable-gpu"],
        )
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        url = f"http://127.0.0.1:{server.server_port}/static/index.html?mock=1"
        page.goto(url, wait_until="networkidle")

        def drag(source, x, y, preview):
            box = page.locator(f'[data-pane="{source}"] .tile-head').bounding_box()
            page.mouse.move(box["x"] + 50, box["y"] + 15)
            page.mouse.down()
            page.mouse.move(x, y, steps=8)
            assert page.locator(".drag-pill").count() == 1, errors
            assert page.locator(preview).count() == 1
            page.mouse.up()

        def slot(name):
            return page.locator(f'[data-pane="{name}"]').evaluate("e => [e.style.gridColumn,e.style.gridRow]")

        before = {name: slot(name) for name in ("planner", "writer", "builder1", "builder2")}
        page.locator('[data-pane="planner"] .tile-head button[aria-label="Maximize or restore"]').click()
        page.get_by_role("button", name="Auto-retile panes (Alt+Shift+R)").click()
        assert page.locator(".tile.maximized").count() == 0
        assert page.locator(".notice-text").inner_text() == "Retiled 4 panes"
        page.get_by_role("button", name="Undo", exact=True).click()
        assert {name: slot(name) for name in before} == before
        assert page.locator('[data-pane="planner"].maximized').count() == 1
        page.locator('[data-pane="planner"] .tile-head button[aria-label="Maximize or restore"]').click()
        terminal = page.locator('[data-pane="planner"] .xterm-helper-textarea')
        terminal.focus()
        terminal.evaluate("e => { window.terminalKeys = []; e.addEventListener('keydown', event => window.terminalKeys.push(event.code)); }")
        page.keyboard.press("Alt+Shift+R")
        assert page.locator(".notice-text").inner_text() == "Retiled 4 panes"
        assert "KeyR" not in page.evaluate("window.terminalKeys")
        terminal.focus()
        page.keyboard.press("A")
        assert "KeyA" in page.evaluate("window.terminalKeys")
        page.locator('[data-pane="planner"] .tile-head button[aria-label="Maximize or restore"]').click()
        page.get_by_role("button", name="Undo", exact=True).click()
        assert page.locator('[data-pane="planner"].maximized').count() == 1
        assert page.locator(".notice-text").inner_text() == "Layout changed; undo is no longer available."
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.reload(wait_until="networkidle")

        saved_layouts = [
            [[0, 0, 12, 8], [0, 8, 12, 8], [0, 16, 12, 8], [0, 24, 12, 8]],
            [[0, 0, 9, 16], [9, 0, 3, 5], [9, 5, 3, 5], [9, 10, 3, 5]],
        ]
        for saved_layout in saved_layouts:
            layout = {
                name: dict(zip(("x", "y", "w", "h"), rect, strict=True))
                for name, rect in zip(before, saved_layout, strict=True)
            }
            page.evaluate(
                '''layout => localStorage.setItem('termgrid-mock-settings', JSON.stringify({
                    preset: 'stack', workspaces: [
                        {id: 'saved', name: 'Team A', layout},
                        {id: 'empty', name: 'Empty', layout: {}},
                    ]
                }))''',
                layout,
            )
            page.reload(wait_until="networkidle")
            assert page.get_by_role("button", name="Layout presets").count() == 0
            assert slot("planner") == [f"1 / span {saved_layout[0][2]}", f"1 / span {saved_layout[0][3]}"]
            page.get_by_role("button", name="Empty", exact=True).click()
            assert page.get_by_role("button", name="Auto-retile panes (Alt+Shift+R)").is_disabled()
            page.get_by_role("button", name="Team A").click()
            initial = slot("planner"), slot("writer")
            grid = page.locator(".grid").bounding_box()
            dest = page.locator('[data-pane="writer"]').bounding_box()
            y = max(dest["y"] + 45, min(dest["y"] + dest["height"] / 2, grid["y"] + grid["height"] - 45))
            drag("planner", dest["x"] + dest["width"] / 2, y, ".swap-target")
            assert (slot("planner"), slot("writer")) == initial[::-1]
            grid = page.locator(".grid").bounding_box()
            drag("planner", grid["x"] + 5, grid["y"] + grid["height"] / 2, ".edge-left")
            assert slot("planner") == ["1 / span 6", "1 / span 12"]
            page.wait_for_function("!Object.hasOwn(JSON.parse(localStorage.getItem('termgrid-mock-settings')), 'preset')")
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.goto(url, wait_until="networkidle")
        initial = slot("planner"), slot("writer")
        dest = page.locator('[data-pane="writer"]').bounding_box()
        drag("planner", dest["x"] + dest["width"] / 2, dest["y"] + dest["height"] / 2, ".swap-target")
        assert (slot("planner"), slot("writer")) == initial[::-1]
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert (slot("planner"), slot("writer")) == initial[::-1]
        expected = {
            "left": ["1 / span 6", "1 / span 12"],
            "right": ["7 / span 6", "1 / span 12"],
            "top": ["1 / span 12", "1 / span 6"],
            "bottom": ["1 / span 12", "7 / span 6"],
        }
        for edge in ("left", "right", "top", "bottom"):
            grid = page.locator(".grid").bounding_box()
            x = grid["x"] + (5 if edge == "left" else grid["width"] - 5 if edge == "right" else grid["width"] / 2)
            y = grid["y"] + (5 if edge == "top" else grid["height"] - 5 if edge == "bottom" else grid["height"] / 2)
            drag("planner", x, y, f".edge-{edge}")
            assert slot("planner") == expected[edge]
            assert page.evaluate("""() => [...document.querySelectorAll('.tile')].every(el => {
                const a=el.getBoundingClientRect(), g=document.querySelector('.grid').getBoundingClientRect();
                return a.left >= g.left && a.right <= g.right && a.top >= g.top && a.bottom <= g.bottom;
            })""")
        tab = page.get_by_role("button", name="Team B").bounding_box()
        drag("planner", tab["x"] + tab["width"] / 2, tab["y"] + tab["height"] / 2, ".tab.drop-target")
        assert page.locator('[data-pane="planner"]').count() == 0
        page.get_by_role("button", name="Team B").click()
        assert page.locator('[data-pane="planner"]').count() == 1
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert page.locator('[data-pane="planner"]').count() == 1
        assert not errors, errors
        print("PASS: pointer swap, persistence, four edge docks, viewport fit and cross-workspace move")
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
