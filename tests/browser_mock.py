"""Opt-in headless mock UI checks; starts only a loopback server on a spare port."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
handler = partial(SimpleHTTPRequestHandler, directory=str(root))
ThreadingHTTPServer.request_queue_size = 32
server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
            args=["--disable-gpu"],
        )
        page = browser.new_page(viewport={"width": 1280, "height": 760})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html?mock=1", wait_until="networkidle")
        assert page.get_by_role("button", name="Team A").get_attribute("aria-selected") == "true"
        assert page.get_by_role("button", name="cmd", exact=True).count() == 0
        assert page.locator(".tile").count() == 4
        assert page.locator(".health").count() == 0
        assert page.locator(".tab-status[data-status=running]").count() == 2
        assert page.locator(".tile-agent-badge[data-template=planner][data-tooltip=Planner]").count() == 1
        assert page.locator(".tile-agent-badge[data-template=writer][data-tooltip=Writer]").count() == 1
        assert page.locator(".tile-agent-badge[data-template=builder][data-tooltip=Builder]").count() == 2
        page.locator(".tile-agent-badge[data-template=planner]").hover()
        assert page.locator(".floating-tooltip").inner_text() == "Planner"
        head = page.locator(".tile-head").first
        box = head.bounding_box()
        page.mouse.move(box['x'] + 70, box['y'] + 15)
        page.mouse.down()
        page.mouse.move(box['x'] + 85, box['y'] + 15)
        assert page.locator(".drag-pill .tile-agent-badge[data-template=planner]").count() == 1
        page.mouse.move(0, 0)
        page.mouse.up()
        assert page.locator(".terminal").first.evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(17, 22, 34)"
        page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: {writeText: async () => {}}})")
        copy = page.get_by_role("button", name="Copy output").first
        copy.click()
        assert "copied" in copy.get_attribute("class")
        page.wait_for_function("!document.querySelector('.copied')", timeout=3000)
        page.get_by_role("button", name="Add pane", exact=True).click()
        assert page.locator(".dialog").is_visible()
        page.locator(".dialog button[value=cancel]").click()
        for size in ({"width": 1000, "height": 700}, {"width": 1280, "height": 760}):
            page.set_viewport_size(size)
            page.wait_for_timeout(150)
            assert page.evaluate("""() => {
                const grid = document.querySelector('.grid').getBoundingClientRect();
                return [...document.querySelectorAll('.tile')].every(tile => {
                    const rect = tile.getBoundingClientRect();
                    return rect.top >= grid.top && rect.bottom <= grid.bottom;
                });
            }"""), f"default tiles should fit within the workspace at {size}"
        assert page.get_by_role("button", name="Settings", exact=True).is_enabled()
        page.get_by_role("button", name="Settings", exact=True).click()
        page.locator('[data-section=appearance]').click()
        assert page.locator(".settings-workspace[aria-selected=true]").count() == 1
        page.get_by_label("TermGrid terminal font size", exact=True).fill("16")
        page.keyboard.press("Escape")
        page.locator(".suite-settings").wait_for(state="hidden")
        page.get_by_role("button", name="Settings", exact=True).click()
        page.locator('[data-section=appearance]').click()
        assert page.get_by_label("TermGrid terminal font size", exact=True).input_value() == "16"
        page.keyboard.press("Escape")
        theme = page.locator('[data-action="theme"]')
        assert "System" in theme.get_attribute("data-tooltip")
        theme.click()
        assert "Day" in theme.get_attribute("data-tooltip")
        theme.click()
        assert "Night" in theme.get_attribute("data-tooltip")
        theme.click()
        assert "System" in theme.get_attribute("data-tooltip")
        page.get_by_role("button", name="Settings", exact=True).click()
        page.locator('[data-section=appearance]').click()
        page.get_by_label("TermGrid terminal font size", exact=True).fill("9")
        assert page.get_by_label("TermGrid terminal font size", exact=True).evaluate("input => !input.validity.valid")
        page.get_by_label("TermGrid terminal font size", exact=True).blur()
        assert page.get_by_label("TermGrid terminal font size", exact=True).input_value() == "16"
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Add workspace").click()
        assert page.get_by_role("button", name="Add cmd").count() == 1
        assert page.locator(".dialog-body button[aria-label='Cancel']").count() == 0
        page.get_by_label("Workspace name").fill("Empty")
        page.get_by_label("Workspace name").press("Enter")
        assert page.locator(".dialog").is_visible()
        assert page.get_by_role("button", name="Chatroom", exact=True).evaluate("el => document.activeElement === el")
        page.keyboard.press("Tab")
        assert page.get_by_role("button", name="Team Builder", exact=True).evaluate("el => document.activeElement === el")
        page.keyboard.press("Shift+Tab")
        assert page.get_by_role("button", name="Chatroom", exact=True).evaluate("el => document.activeElement === el")
        page.get_by_role("button", name="Add Builder").click()
        page.locator(".dialog button[value=cancel]").click()
        assert page.get_by_role("button", name="Empty").count() == 0
        page.get_by_role("button", name="Add workspace").click()
        page.get_by_label("Workspace name").fill("Empty")
        page.get_by_role("button", name="Add Builder").click()
        page.get_by_label("Pane name").fill("Planner")
        page.get_by_label("Pane name").press("Enter")
        assert page.locator(".dialog").is_visible()
        page.get_by_label("Pane name").fill("test-agent")
        page.get_by_label("Pane name").press("Enter")
        page.get_by_role("button", name="Empty").wait_for(state="visible")
        page.get_by_role("button", name="Empty").click()
        page.get_by_label("Close tab", exact=True).click()
        page.locator(".dialog button[value=confirm]").click()
        page.get_by_role("button", name="Empty").wait_for(state="detached")
        page.get_by_role("button", name="Team A").click()
        page.locator('.tile-status').first.hover()
        assert page.locator('.floating-tooltip').is_visible()
        assert page.locator('.floating-tooltip').text_content() == 'running'
        assert page.locator('.tile-status').first.get_attribute('title') is None
        page.locator('[data-action="add-workspace"]').hover()
        assert page.locator('.floating-tooltip').evaluate("e => { const r=e.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }")
        assert page.evaluate("""() => {
            const el = document.createElement('div');
            document.body.append(el);
            const terminal = new Terminal({ disableStdin: true });
            terminal.open(el);
            terminal.focus();
            const focused = document.activeElement === terminal.textarea;
            terminal.dispose();
            el.remove();
            return focused;
        }"""), "read-only terminals must remain focusable to request ownership"
        head = page.locator(".tile-head").first
        first = page.locator(".tile").first
        before = first.evaluate("(element) => element.style.gridColumn")
        head.focus()
        page.keyboard.press("Alt+ArrowRight")
        after = first.evaluate("(element) => element.style.gridColumn")
        assert before != after
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert page.locator(".tile").first.evaluate("(element) => element.style.gridColumn") == after
        page.get_by_role("button", name="Team B").click()
        assert page.locator(".tile").count() == 4
        page.get_by_role("button", name="Team A").click()
        assert page.locator(".tile").count() == 4
        tile = page.locator(".tile").first
        before_resize = tile.evaluate("(element) => element.style.gridColumn")
        before_row = tile.evaluate("(element) => element.style.gridRow")
        tile.locator(".resize-se").scroll_into_view_if_needed()
        handle = tile.locator(".resize-se").bounding_box()
        page.mouse.move(handle["x"] + 6, handle["y"] + 6)
        page.mouse.down()
        page.mouse.move(handle["x"] - 90, handle["y"] - 50, steps=5)
        page.mouse.up()
        assert tile.evaluate("(element) => element.style.gridColumn") != before_resize
        assert tile.evaluate("(element) => element.style.gridRow") != before_row
        page.get_by_role("button", name="Team A").drag_to(page.get_by_role("button", name="Team B"))
        assert page.locator(".tab").all_text_contents() == ["Team B", "Team A"]
        page.locator(".tile-head").first.focus()
        page.keyboard.press("f")
        assert page.locator(".tile.maximized").count() == 1
        page.wait_for_timeout(450)
        page.reload(wait_until="networkidle")
        assert page.locator(".tile.maximized").count() == 1
        page.keyboard.press("Escape")
        assert page.locator(".tile.maximized").count() == 0
        page.locator(".tile-head").first.drag_to(page.get_by_role("button", name="Team B"))
        assert page.locator(".tile").count() == 3
        page.get_by_role("button", name="Team B").click()
        assert page.locator(".tile").count() == 5
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.goto(
            f"http://127.0.0.1:{server.server_port}/static/index.html?mock=1&testFlood=1", wait_until="networkidle"
        )
        handle = page.locator(".tile").first.locator(".resize-se")
        handle.scroll_into_view_if_needed()
        box = handle.bounding_box()
        page.mouse.move(box["x"] + 6, box["y"] + 6)
        page.mouse.down()
        page.evaluate("""() => {
            for (let i = 0; i < 9; i++) window.dispatchEvent(new CustomEvent('termgrid-mock-output', {
                detail: { id: 'planner', size: 262144 }
            }));
        }""")
        page.mouse.up()
        page.wait_for_function("() => window.__termgridMockConnections.planner === 2")
        assert not errors, errors
        print("PASS: tabs, resize, replay after drag overflow, movement, maximize, reload; no page errors")
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
