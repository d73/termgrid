"""Headless pointer drag integration on the mock transport."""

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
            executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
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

        before = {name: slot(name) for name in ("claude", "agy", "codex1", "codex2")}
        page.locator('[data-pane="claude"] .tile-head button[aria-label="Maximize or restore"]').click()
        page.get_by_role("button", name="Auto-retile panes (Alt+Shift+R)").click()
        assert page.locator(".tile.maximized").count() == 0
        assert page.locator(".notice-text").inner_text() == "Retiled 4 panes"
        page.get_by_role("button", name="Undo", exact=True).click()
        assert {name: slot(name) for name in before} == before
        assert page.locator('[data-pane="claude"].maximized').count() == 1
        page.locator('[data-pane="claude"] .tile-head button[aria-label="Maximize or restore"]').click()
        page.get_by_role("button", name="Launcher", exact=True).click()
        assert page.get_by_role("button", name="Auto-retile panes (Alt+Shift+R)").is_disabled()
        page.get_by_role("button", name="Team A").click()
        terminal = page.locator('[data-pane="claude"] .xterm-helper-textarea')
        terminal.focus()
        terminal.evaluate("e => { window.terminalKeys = []; e.addEventListener('keydown', event => window.terminalKeys.push(event.code)); }")
        page.keyboard.press("Alt+Shift+R")
        assert page.locator(".notice-text").inner_text() == "Retiled 4 panes"
        assert "KeyR" not in page.evaluate("window.terminalKeys")
        terminal.focus()
        page.keyboard.press("A")
        assert "KeyA" in page.evaluate("window.terminalKeys")
        page.locator('[data-pane="claude"] .tile-head button[aria-label="Maximize or restore"]').click()
        page.get_by_role("button", name="Undo", exact=True).click()
        assert page.locator('[data-pane="claude"].maximized').count() == 1
        assert page.locator(".notice-text").inner_text() == "Layout changed; undo is no longer available."
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.reload(wait_until="networkidle")

        for preset_name in ("stack", "focus"):
            page.get_by_role("button", name="Layout presets").click()
            page.get_by_label("Layout preset", exact=True).select_option(preset_name)
            page.locator(".dialog button[value=confirm]").click()
            initial = slot("claude"), slot("agy")
            grid = page.locator(".grid").bounding_box()
            dest = page.locator('[data-pane="agy"]').bounding_box()
            y = max(dest["y"] + 45, min(dest["y"] + dest["height"] / 2, grid["y"] + grid["height"] - 45))
            drag("claude", dest["x"] + dest["width"] / 2, y, ".swap-target")
            assert (slot("claude"), slot("agy")) == initial[::-1]
            grid = page.locator(".grid").bounding_box()
            drag("claude", grid["x"] + 5, grid["y"] + grid["height"] / 2, ".edge-left")
            assert slot("claude") == ["1 / span 6", "1 / span 12"]
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.goto(url, wait_until="networkidle")
        initial = slot("claude"), slot("agy")
        dest = page.locator('[data-pane="agy"]').bounding_box()
        drag("claude", dest["x"] + dest["width"] / 2, dest["y"] + dest["height"] / 2, ".swap-target")
        assert (slot("claude"), slot("agy")) == initial[::-1]
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert (slot("claude"), slot("agy")) == initial[::-1]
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
            drag("claude", x, y, f".edge-{edge}")
            assert slot("claude") == expected[edge]
            assert page.evaluate("""() => [...document.querySelectorAll('.tile')].every(el => {
                const a=el.getBoundingClientRect(), g=document.querySelector('.grid').getBoundingClientRect();
                return a.left >= g.left && a.right <= g.right && a.top >= g.top && a.bottom <= g.bottom;
            })""")
        tab = page.get_by_role("button", name="Team B").bounding_box()
        drag("claude", tab["x"] + tab["width"] / 2, tab["y"] + tab["height"] / 2, ".tab.drop-target")
        assert page.locator('[data-pane="claude"]').count() == 0
        page.get_by_role("button", name="Team B").click()
        assert page.locator('[data-pane="claude"]').count() == 1
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert page.locator('[data-pane="claude"]').count() == 1
        assert not errors, errors
        print("PASS: pointer swap, persistence, four edge docks, viewport fit and cross-workspace move")
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
