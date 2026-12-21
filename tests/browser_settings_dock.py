"""Run python -m tests.browser_settings_dock with a sibling aiChat checkout."""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser_fixture import serve_browser_files

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT.parent / "aiChat"
sys.path.insert(0, str(CHAT / "tests/browser"))
from side_panels import mock_chat_routes  # noqa: E402


def check_labels(page, host):
    settings = {"theme": "dark", "workspaces": [
        {"id": "team-a", "name": "JLA-HQ", "layout": {}},
        {"id": "team-b", "name": "Superheroes", "layout": {}},
    ]}
    page.add_init_script(f"localStorage.setItem('termgrid-mock-settings', JSON.stringify({json.dumps(settings)}))")
    page.goto(host + "/static/index.html?mock=1", wait_until="networkidle")
    page.locator('[data-action="settings"]').click()
    nav = page.locator(".suite-settings nav")
    nav.get_by_role("button", name="Sounds").click()
    buttons = nav.get_by_role("button")
    expect(buttons).to_have_count(6)
    for width in (1100, 640, 390, 1440):
        page.set_viewport_size({"width": width, "height": 720})
        assert buttons.evaluate_all("""items => items.every(button => {
            const text = document.createRange();
            text.selectNodeContents(button);
            const box = button.getBoundingClientRect();
            return [...text.getClientRects()].every(r => r.left >= box.left && r.right <= box.right);
        })"""), width
        assert nav.evaluate("el => el.scrollWidth <= el.clientWidth")
    buttons.first.focus()
    for button in buttons.all()[1:]:
        page.keyboard.press("Tab")
        expect(button).to_be_focused()
        expect(button).to_be_in_viewport(ratio=1)
    page.keyboard.press("Escape")
    expect(nav).to_be_hidden()


def check(page, host, chat):
    page.set_default_timeout(5000)
    mock_chat_routes(page, lambda socket: socket.on_message(lambda _: None))
    settings = {"workspaces": [{"id": "chat", "name": "aiChat", "type": "web",
                                "url": chat + "/static/index.html", "layout": {}}]}
    page.add_init_script(f"localStorage.setItem('termgrid-mock-settings', JSON.stringify({json.dumps(settings)}))")
    page.goto(host + "/static/index.html?mock=1", wait_until="networkidle")
    frame = page.frame_locator(".web-workspace iframe")
    assert page.locator(".web-workspace iframe").bounding_box()["height"] > page.viewport_size["height"] / 2
    tools = page.locator(".web-workspace .web-tools")
    expect(tools).to_be_hidden()
    draft = frame.locator("#input")
    draft.evaluate("""() => appendMessage({id: 1, type: 'chat', sender: 'Tester',
        channel: 'general', time: '09:00', text: 'Check the settings panel.'}, {history: true})""")
    draft.fill("keep this draft")
    panel = frame.locator("#settings-bar")
    gear = page.locator('[data-action="settings"]')
    for button in (frame.locator("#settings-toggle"), gear):
        button.click()
        expect(page.locator(".suite-chat")).to_be_visible()
        page.locator('[data-section="general"]').click()
        expect(panel).to_have_attribute("inert", "")
        page.keyboard.press("Escape")
        expect(page.locator(".suite-settings")).to_be_hidden()
        expect(button).to_be_focused()
        expect(draft).to_have_value("keep this draft")

    for button in (frame.locator("#settings-toggle"), gear):
        button.click()
        expect(page.locator(".suite-frame")).to_be_visible()
        expect(panel).to_be_visible()
        expect(frame.locator("#settings-bar .side-panel-grip")).to_be_visible()
        panel.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
        expect(frame.get_by_text("Check the settings panel.")).to_be_visible()
        for item in (draft, frame.locator("#messages")):
            box = item.bounding_box()
            assert box["width"] > 200 and box["x"] + box["width"] <= panel.bounding_box()["x"] + 1
        width = panel.bounding_box()["width"]
        frame.locator("#settings-bar .side-panel-grip").press("ArrowLeft")
        assert panel.bounding_box()["width"] > width
        draft.click()
        page.get_by_role("button", name="Close settings").click()
        expect(panel).to_have_attribute("inert", "")
        expect(draft).to_have_value("keep this draft")
        expect(button).to_be_focused()
    gear.click()
    expect(panel).to_have_class(re.compile("suite-panel"))
    for width in (701, 700, 390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        panel.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
        assert panel.bounding_box()["width"] <= max(260, width / 2)
        if width >= 700:
            assert draft.bounding_box()["x"] + draft.bounding_box()["width"] <= panel.bounding_box()["x"] + 1
    panel.locator(".side-panel-close").click()
    expect(gear).to_be_focused()
    for width in (701, 700, 390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        frame.locator("#settings-toggle").click()
        expect(panel).to_have_class(re.compile("suite-panel"))
        grip = panel.locator(".side-panel-grip")
        grip.press("End")
        panel.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
        assert panel.bounding_box()["width"] <= max(260, width / 2)
        grip.press("Escape")
        expect(page.locator(".suite-settings")).to_be_hidden()
        expect(frame.locator("#settings-toggle")).to_be_focused()
        expect(draft).to_have_value("keep this draft")
    gear.click()
    page.locator('[data-section="general"]').click()
    expect(panel).to_have_attribute("inert", "")
    dock = page.locator(".suite-settings")
    assert dock.bounding_box()["x"] >= 600
    expect(draft).to_be_visible()
    width = dock.bounding_box()["width"]
    page.get_by_role("separator", name="Resize settings").press("ArrowLeft")
    assert dock.bounding_box()["width"] > width
    handle = page.locator(".suite-grip").bounding_box()
    page.mouse.move(handle["x"] + 2, handle["y"] + 50)
    page.mouse.down()
    page.mouse.move(handle["x"] - 40, handle["y"] + 50)
    page.mouse.up()
    assert dock.bounding_box()["width"] > width + 40
    page.keyboard.press("Escape")
    expect(dock).to_be_hidden()
    expect(tools).to_be_hidden()
    expect(draft).to_have_value("keep this draft")

    # A non-chat page in the same tab must still offer the original link and Reload.
    page.route("**/ordinary", lambda route: route.fulfill(content_type="text/html", body="<p>Other page</p>"))
    frame.locator("body").evaluate("() => location.assign('/ordinary')")
    expect(frame.get_by_text("Other page")).to_be_visible()
    expect(tools.get_by_role("link")).to_have_attribute("href", chat + "/static/index.html")
    tools.get_by_role("button", name="Reload").click()
    expect(draft).to_be_visible()
    expect(tools).to_be_hidden()


if __name__ == "__main__":
    with serve_browser_files(ROOT) as host, serve_browser_files(CHAT) as chat, sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        check(browser.new_page(viewport={"width": 1440, "height": 900}), host, chat)
        check_labels(browser.new_page(), host)
        browser.close()
