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
        {"id": "web", "name": "aiChat", "type": "web", "url": "https://example.invalid/", "layout": {}},
    ]}
    page.add_init_script(f"localStorage.setItem('termgrid-mock-settings', JSON.stringify({json.dumps(settings)}))")
    page.goto(host + "/static/index.html?mock=1", wait_until="networkidle")
    page.locator('[data-action="settings"]').click()
    nav = page.locator(".suite-settings nav")
    nav.get_by_role("button", name="Sounds").click()
    terminal = nav.locator('[data-section=terminal]')
    terminal.hover()
    expect(terminal).to_have_css("border-top-color", "rgba(0, 0, 0, 0)")
    expect(nav.locator('[aria-current]')).to_have_attribute("data-section", "sounds")
    expect(nav.locator('[data-section=workspaces]')).to_have_count(0)
    expect(nav.locator('[data-group=Apps], [data-section="app:web"]')).to_have_count(0)
    expect(nav.locator('[aria-expanded=true]')).to_have_count(3)
    nav.locator('[data-group=Shared]').click()
    expect(nav.locator('[data-section=sounds]')).to_be_hidden()
    nav.locator('[data-section=terminal]').click()
    expect(nav.locator('[aria-expanded=true]')).to_have_count(2)
    nav.locator('[data-group=Shared]').click()
    expect(nav.locator('[aria-current]')).to_have_attribute('data-section','terminal')
    expect(nav.locator('[aria-expanded=true]')).to_have_count(3)
    buttons = nav.get_by_role("button")
    expect(buttons).to_have_count(8)
    for width in (1100, 640, 390, 1440):
        page.set_viewport_size({"width": width, "height": 720})
        assert buttons.evaluate_all("""items => items.every(button => {
            const text = document.createRange();
            text.selectNodeContents(button);
            const box = button.getBoundingClientRect();
            return [...text.getClientRects()].every(r => r.left >= box.left && r.right <= box.right);
        })"""), width
        if width > 680:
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
    messages = []
    mock_chat_routes(page, lambda socket: socket.on_message(lambda msg: messages.append(json.loads(msg))))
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
    draft.evaluate("""() => {
        localStorage.setItem(SIDE_PANEL_KEY, 'settings');
        restoreSidePanel();
        localStorage.removeItem(SIDE_PANEL_KEY);
    }""")
    expect(panel).to_have_attribute("inert", "")
    gear = page.locator('[data-action="settings"]')
    expect(frame.locator("#settings-toggle")).to_be_hidden()
    gear.click()
    nav = page.locator(".suite-settings nav")
    expect(nav.locator('[data-section="general"]')).to_have_count(0)
    expect(nav.locator('[aria-current]')).to_have_attribute('data-section','themes')
    nav.get_by_role("button", name="Alerts & sounds").click()
    expect(panel.locator("details[open] h3:first-of-type + .settings-field #setting-attention-color")).to_be_visible()
    expect(panel.locator(".away-mute-setting + #suite-volume-row")).to_be_visible()
    panel.evaluate("el => el.appendChild(document.createElement('dialog')).showModal()")
    page.keyboard.press("Escape")
    expect(panel.locator("dialog[open]")).to_have_count(0)
    expect(panel).to_be_visible()
    panel.evaluate("el => el.ownerDocument.activeElement.blur()")
    page.keyboard.press("Escape")
    expect(nav).to_be_hidden()
    gear.click()
    nav.locator('[data-section=themes]').click()
    expect(page.locator("[data-mode]")).to_have_count(0)
    nav.locator('[data-section=appearance]').click()
    expect(page.locator("[data-mode]")).to_have_text(["System", "Day", "Night"])
    for mode in ("dark", "system", "light"):
        button = page.locator(f"[data-mode={mode}]")
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".font-card")).to_have_count(2)
    page.get_by_label("aiChat messages font size", exact=True).fill("17")
    page.get_by_label("Chat palette").select_option("green")
    page.get_by_label("Contrast", exact=True).select_option("high")
    expect(frame.locator("#setting-contrast")).to_have_value("high")
    expect(frame.locator("#setting-font-size")).to_have_value("17")
    page.get_by_label("TermGrid terminal font size", exact=True).fill("15")
    expect(page.locator(".sample").first).to_have_css("font-size", "15px")
    expect(frame.locator("#setting-font-size")).to_have_value("17")
    expect(frame.locator("#setting-contrast")).to_have_value("high")
    expect(frame.locator('input[name=theme_palette][value=green]')).to_be_checked()
    assert any(msg.get("data") == {"font_size": 17} for msg in messages)
    page.wait_for_function("JSON.parse(localStorage.getItem('termgrid-mock-settings')).fontSize === 15")
    page.set_viewport_size({"width": 390, "height": 900})
    cards = page.locator(".font-card")
    assert cards.last.bounding_box()["y"] > cards.first.bounding_box()["y"]
    page.set_viewport_size({"width": 1440, "height": 900})
    nav.get_by_role("button", name="Alerts & sounds").click()
    panel.get_by_label("Alert volume (%)").fill("45")
    panel.get_by_label("Alert volume (%)").press("Tab")
    page.wait_for_function("window.suiteVolume === 0.45")
    expect(panel.locator("details[open]")).to_have_attribute("data-section", "alerts")
    page.keyboard.press("Control+k")
    search = page.get_by_role("searchbox", name="Search settings")
    expect(search).to_be_focused()
    search.fill("email")
    search.press("Enter")
    expect(panel.locator("details[open]")).to_have_attribute("data-section", "away")
    page.locator(".suite-settings nav").get_by_role("button", name="Profile").click()
    expect(page.locator(".suite-chat")).to_be_visible()
    if nav.locator('[data-section=appearance]').is_hidden():
        nav.locator('[data-group=Shared]').click()
    nav.locator('[data-section=appearance]').click()
    expect(panel).to_have_attribute("inert", "")
    page.keyboard.press("Escape")
    expect(page.locator(".suite-settings")).to_be_hidden()
    expect(gear).to_be_focused()
    expect(draft).to_have_value("keep this draft")

    gear.click()
    nav.get_by_role("button", name="Profile").click()
    expect(page.locator(".suite-frame")).to_be_visible()
    expect(panel).to_be_visible()
    expect(panel.locator(".side-panel-grip")).to_be_hidden()
    expect(draft).to_be_hidden()
    expect(frame.locator("#messages")).to_be_hidden()
    page.get_by_role("button", name="Close settings").click()
    expect(panel).to_have_attribute("inert", "")
    expect(draft).to_have_value("keep this draft")
    expect(gear).to_be_focused()
    gear.click()
    nav.get_by_role("button", name="Profile").click()
    expect(panel).to_have_class(re.compile("suite-panel"))
    for width in (701, 700, 390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        panel.evaluate("el => Promise.all(el.getAnimations().map(a => a.finished))")
        bounds = page.locator(".web-workspace iframe").bounding_box()
        column = panel.locator('.settings-sections').bounding_box()
        assert column['width'] <= 760
        assert abs(column['x'] + column['width']/2 - bounds['x'] - bounds['width']/2) < 10
        box = panel.bounding_box()
        assert all(abs(box[key] - bounds[key]) <= 1 for key in bounds), (box, bounds)
    page.get_by_role("button", name="Close settings").click()
    expect(gear).to_be_focused()
    for width in (701, 700, 390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        gear.click()
        nav.get_by_role("button", name="Profile").click()
        expect(panel).to_have_class(re.compile("suite-panel"))
        panel.locator(".side-panel-title").press("Escape")
        expect(page.locator(".suite-settings")).to_be_hidden()
        expect(gear).to_be_focused()
        expect(draft).to_have_value("keep this draft")
    gear.click()
    if nav.locator('[data-section=appearance]').is_hidden():
        nav.locator('[data-group=Shared]').click()
    nav.locator('[data-section=appearance]').click()
    expect(panel).to_have_attribute("inert", "")
    settings = page.locator(".suite-settings")
    assert settings.bounding_box()["width"] == page.locator(".workspace-stage").bounding_box()["width"]
    expect(page.locator(".web-workspace iframe")).to_be_hidden()
    page.keyboard.press("Escape")
    expect(settings).to_be_hidden()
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
    expect(frame.locator("#settings-toggle")).to_be_hidden()

    page.goto(chat + "/static/index.html", wait_until="networkidle")
    page.locator("#settings-toggle").click()
    expect(page.locator("#settings-toggle")).to_have_attribute("aria-expanded", "true")


def check_terminal_first(page, host, chat):
    page.set_default_timeout(5000)
    mock_chat_routes(page, lambda socket: socket.on_message(lambda _: None))
    settings = {"workspaces": [
        {"id": "terminal", "name": "Terminals", "layout": {}},
        {"id": "chat", "name": "aiChat", "type": "web", "url": chat + "/static/index.html", "layout": {}},
    ]}
    page.add_init_script(f"localStorage.setItem('termgrid-mock-settings', JSON.stringify({json.dumps(settings)}))")
    page.goto(host + "/static/index.html?mock=1", wait_until="networkidle")
    page.locator('[data-action="settings"]').click()
    page.locator(".suite-settings nav").get_by_role("button", name="Appearance").click()
    expect(page.locator(".font-card")).to_have_count(2)


def check_editor_order(page, host, chat):
    page.set_default_timeout(5000)
    mock_chat_routes(page, lambda socket: socket.on_message(lambda _: None))
    spaces = [
        {"id": "chat", "name": "aiChat", "type": "web", "url": chat + "/static/index.html", "layout": {}},
        {"id": "a", "name": "First", "layout": {}},
        {"id": "b", "name": "Second", "layout": {}},
    ]
    page.add_init_script(f"localStorage.setItem('termgrid-mock-settings', JSON.stringify({{workspaces:{json.dumps(spaces)}}}))")
    page.goto(host + "/static/index.html?mock=1", wait_until="networkidle")
    page.locator('[data-action="settings"]').click()
    page.get_by_role("button", name="Edit Default", exact=True).click()
    editor = page.frame_locator(".theme-editor-view iframe")
    nav = editor.locator('nav[aria-label="Sample screen"]')
    expect(nav.locator('[aria-pressed=true]')).to_have_text("aiChat")
    def order():
        return nav.locator('button').evaluate_all("""buttons => buttons.sort((a,b) =>
            a.getBoundingClientRect().left - b.getBoundingClientRect().left).map(b => b.textContent)""")
    assert order() == ["aiChat", "TermGrid", "Team Builder"]
    expect(editor.frame_locator("iframe").locator("#messages")).to_be_visible()
    nav.get_by_text("aiChat", exact=True).focus()
    page.keyboard.press("Tab")
    expect(nav.get_by_text("TermGrid", exact=True)).to_be_focused()
    page.keyboard.press("Enter")
    expect(editor.frame_locator("iframe").locator(".terminal").first).to_be_visible()
    page.evaluate("""async () => {
        const {store} = await import('/static/workspace-store.js');
        const spaces = store.state.settings.workspaces;
        spaces.unshift({id:'builder',name:'Design',type:'web',url:'termgrid://team-builder',layout:{}});
        document.querySelector('.tabs').append(document.createTextNode(''));
    }""")
    assert order() == ["Team Builder", "aiChat", "TermGrid"]
    expect(nav.locator('[aria-pressed=true]')).to_have_text("TermGrid")
    nav.get_by_text("Team Builder", exact=True).click()
    expect(editor.frame_locator("iframe").locator(".rail").first).to_be_visible()
    page.close()


if __name__ == "__main__":
    with serve_browser_files(ROOT) as host, serve_browser_files(CHAT) as chat, sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        check(browser.new_page(viewport={"width": 1440, "height": 900}), host, chat)
        check_labels(browser.new_page(), host)
        check_terminal_first(browser.new_page(), host, chat)
        check_editor_order(browser.new_page(), host, chat)
        browser.close()
