"""Headless smoke check for the shared dialog and pane picker lifecycle."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check_tab_focus(page):
    active_tab = page.get_by_role("button", name="Team A", exact=True)
    active_tab.press("F2")
    expect(page.get_by_role("textbox", name="Tab name")).to_be_focused()
    page.keyboard.press("Escape")
    expect(active_tab).to_be_focused()


def check_dialogs(page):
    dialog = page.get_by_role("dialog")
    add_pane = page.get_by_role("button", name="Add pane", exact=True)

    def open_writer():
        add_pane.click()
        expect(dialog.get_by_role("button", name="Chatroom", exact=True)).to_be_focused()
        dialog.get_by_role("button", name="Add Writer", exact=True).click()
        expect(writer).to_have_attribute("aria-checked", "true")
        expect(dialog.get_by_role("button", name="Cancel", exact=True)).to_be_focused()

    services = dialog.get_by_role("radiogroup", name="Services")
    planner = services.get_by_role("radio", name="Planner")
    writer = services.get_by_role("radio", name="Writer")
    shell = dialog.get_by_role("button", name="Create PowerShell pane")
    open_writer()
    assert shell.get_attribute("role") is None
    assert shell.evaluate("button => button.tabIndex") == 0
    expect(writer).to_have_attribute("tabindex", "0")
    expect(planner).to_have_attribute("tabindex", "-1")
    writer.focus()
    writer.press("ArrowRight")
    expect(planner).to_be_focused()
    expect(planner).to_have_attribute("aria-checked", "true")
    expect(writer).to_have_attribute("tabindex", "-1")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(add_pane).to_be_focused()

    open_writer()
    expect(planner).to_have_attribute("aria-checked", "false")
    shell.click()
    expect(dialog.get_by_label("Pane name")).to_be_focused()
    assert dialog.get_by_label("Pane name").input_value() == "PowerShell"
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()

    page.get_by_role("button", name="Settings", exact=True).click()
    settings = page.locator(".suite-settings")
    page.keyboard.press("Control+k")
    search = settings.locator('input[type="search"]')
    expect(search).to_be_focused()
    search.fill("scrollback")
    search.press("Enter")
    expect(settings.locator('nav [data-section="terminal"]')).to_have_attribute("aria-current", "page")
    expect(settings.locator(".suite-page > h2")).to_have_text("Terminal")
    page.keyboard.press("Escape")
    expect(settings).to_be_hidden()
    expect(page.locator(".grid")).to_be_visible()

    page.locator(".tile").first.get_by_role("button", name="Close pane").click()
    expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
    expect(dialog.get_by_role("button", name="Confirm")).to_be_enabled()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(page.locator(".tile")).to_have_count(4)


def check_drag_cancellation(page):
    head = page.locator('[data-pane="planner"] .tile-head')
    other = page.locator('[data-pane="writer"]')
    origin = head.bounding_box()
    target = other.bounding_box()
    tiles = page.locator(".grid .tile")
    positions = "tiles => tiles.map(tile => [tile.dataset.pane, tile.style.gridColumn, tile.style.gridRow])"
    initial = tiles.evaluate_all(positions)
    artifacts = page.locator(".drag-pill, .origin-placeholder, .drop-target, .swap-target, .edge-preview, .grid-preview")

    for event in ("pointercancel", "blur"):
        page.mouse.move(origin["x"] + 70, origin["y"] + 15)
        page.mouse.down()
        page.mouse.move(target["x"] + target["width"] / 2, target["y"] + target["height"] / 2)
        expect(page.locator(".drag-pill")).to_be_visible()
        page.evaluate("type => window.dispatchEvent(new Event(type))", event)
        page.mouse.up()
        expect(artifacts).to_have_count(0)
        assert tiles.evaluate_all(positions) == initial


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


def main():
    root = Path(__file__).resolve().parent.parent
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with BrowserTestServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
                    args=["--disable-gpu"],
                )
                page = browser.new_page(viewport={"width": 1280, "height": 760})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html?mock=1", wait_until="networkidle")
                expect(page.locator(".tile")).to_have_count(4)
                check_tab_focus(page)
                check_dialogs(page)
                check_drag_cancellation(page)
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
    print("PASS: tab and dialog focus, dismissal and pointer cancellation")


if __name__ == "__main__":
    main()
