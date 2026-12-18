"""Run python -m tests.browser_theme_roles with a sibling aiChat checkout."""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser_fixture import serve_browser_files

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT.parent / "aiChat"
PACK = """
.ui-theme { --ui-mark: #126789; }
.ui-header { --ui-paper: #132938; --ui-ink: #ffffff; }
.ui-panel { --ui-paper: #113355; }
.ui-content { --ui-canvas: #334455; }
.ui-control { --ui-control: #556677; }
"""
SNAPSHOT = {"directory": {"agents": {}, "teams": {}}, "layouts": []}


def install(page, css, chat=False):
    page.evaluate(
        """([key, css]) => {
        localStorage.setItem(key, JSON.stringify({active:'test',packs:[['test',css]]}));
        window.dispatchEvent(new StorageEvent('storage', {key}));
    }""",
        [("aichat" if chat else "termgrid") + "-theme-packs-v1", css],
    )


def colors(page, selectors):
    return page.evaluate(
        """selectors => selectors.map(s => {
        const el = document.querySelector(s);
        if (!el) throw Error('Missing ' + s);
        return getComputedStyle(el).backgroundColor;
    })""",
        selectors,
    )


def exercise(browser, url, kind):
    page = browser.new_page()
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    chat = kind == "chat"
    if chat:
        sys.path.insert(0, str(CHAT / "tests/browser"))
        from side_panels import mock_chat_routes

        mock_chat_routes(page, lambda socket: socket.on_message(lambda _: None))
        page.goto(url + "/static/index.html")
        targets = ["#app > header", "#channel-sidebar", "#messages", "#input"]
    elif kind == "standalone":
        page.route("**/api/bootstrap", lambda r: r.fulfill(json={"sessionToken": "fixture"}))
        page.route("**/api/teams", lambda r: r.fulfill(json=SNAPSHOT))
        page.route("**/api/teams/providers", lambda r: r.fulfill(json={}))
        page.goto(url + "/static/team-builder.html")
    else:
        page.goto(url + "/static/index.html?mock=1")
        page.wait_for_selector(".tile")
        targets = [".topbar", ".tile", ".grid", ".topbar button"]
        if kind == "embedded":
            page.evaluate(
                """async snapshot => {
                const {openTeams} = await import('/static/teams.js');
                const panel = document.querySelector('#team-panel');
                panel.hidden = false;
                await openTeams({request: async path => path.endsWith('providers') ? {} : snapshot}, true, panel);
            }""",
                SNAPSHOT,
            )
    if kind in ("standalone", "embedded"):
        page.wait_for_selector(".mast", state="attached")
        targets = [".mast", ".rail", ".sheet", ".mast input"]
    for mode in ("light", "dark") if chat else ("day", "night"):
        page.evaluate("mode => document.documentElement.dataset.theme = mode", mode)
        baseline = colors(page, targets)
        for name in ["Default", "Aurora"] + (["Midnight-Lake"] if mode in ("night", "dark") else []):
            install(page, (ROOT / f"static/design/{name}.css").read_text(encoding="utf-8"), chat)
            assert page.locator("#pack-list").input_value() == "test", name
            if kind == "grid" and name == "Default":
                assert (
                    page.locator(".tile .terminal").first.evaluate(
                        "e => getComputedStyle(e).getPropertyValue('--terminal-red').trim()"
                    )
                    == "#ef767a"
                )
        install(page, ".ui-theme { --ui-paper: #123456; }", chat)
        assert colors(page, targets)[0] == "rgb(18, 52, 86)", kind
        install(page, PACK, chat)
        actual = colors(page, targets)
        assert actual == ["rgb(19, 41, 56)", "rgb(17, 51, 85)", "rgb(51, 68, 85)", "rgb(85, 102, 119)"], (kind, actual)
        assert page.locator(targets[0]).first.evaluate("e => getComputedStyle(e).color") == "rgb(255, 255, 255)"
        assert (
            page.locator(targets[1]).first.evaluate("e => getComputedStyle(e).getPropertyValue('--ui-mark').trim()")
            == "#126789"
        )
        install(page, ".ui-header { --ui-paper: #132938; }", chat)
        assert colors(page, targets[:3])[1:] == baseline[1:3]
        install(page, "header, .topbar, .mast {background-color: #123456}", chat)
        assert colors(page, targets)[0] == "rgb(18, 52, 86)"
        for invalid in [
            ".ui-header {--ui-paper: url(https://example.org)}",
            "body {color:red}",
            ".ui-header {color:red;\x00}",
            ".ui-panel {--terminal-red:#000000}",
        ]:
            install(page, invalid, chat)
            assert colors(page, targets) == baseline
            assert "Could not restore" in page.locator("#pack-status").text_content()
    assert not errors, errors
    page.close()
    print("PASS", kind)


def editor_check(browser):
    page = browser.new_page()
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((ROOT / "static/design/Theme-Editor.html").as_uri())
    page.locator("#editor").fill(PACK)
    page.wait_for_function("() => assets.packs[0].includes('#132938')", timeout=5000)
    for i, target in enumerate([".topbar", ".mast", "#app > header"]):
        page.locator("nav button").nth(i).click()
        header = page.frame_locator("iframe").locator(target)
        expect(header).to_have_css("background-color", "rgb(19, 41, 56)")
        page.locator("#mode").click()
        expect(header).to_have_css("background-color", "rgb(19, 41, 56)")
    assert not errors, errors
    page.close()
    print("PASS offline editor")


if __name__ == "__main__":
    with sync_playwright() as pw, serve_browser_files(ROOT) as grid, serve_browser_files(CHAT) as chat:
        browser = pw.chromium.launch()
        for kind in ["grid", "embedded", "standalone", "chat"]:
            exercise(browser, chat if kind == "chat" else grid, kind)
        editor_check(browser)
        browser.close()
