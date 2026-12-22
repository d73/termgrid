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


def check_chat_controls(page):
    page.evaluate("""() => applyAgentConfig({
        first: {label:'First', color:'#66b9ff'}, second: {label:'Second', color:'#53dfba'}
    })""")
    first = page.locator('.mention-toggle[data-agent="first"]')
    second = page.locator('.mention-toggle[data-agent="second"]')
    everyone = page.locator("#mention-all-toggle")
    # Individual agents are in the group picker. The group's own button
    # selects or clears all members without dismissing the picker.
    everyone.click()
    group = page.locator("#recipient-picker > .mention-all-toggle")
    first.click()
    selected = first.evaluate(
        "e => {e.getAnimations().forEach(a => a.finish()); return getComputedStyle(e).borderTopColor}"
    )
    install(page, PACK + """
        .app-aichat .ui-control { background: #36221c; color: #fff0db; border-color: #835035; }
    """, chat=True)
    expect(first).to_have_css("border-top-color", selected)
    expect(first).to_have_attribute("aria-pressed", "true")
    expect(second).to_have_css("background-color", "rgb(54, 34, 28)")
    expect(page.locator("#settings-bar")).to_have_css("background-color", "rgb(17, 51, 85)")
    group.click()
    expect(everyone).to_have_attribute("aria-pressed", "true")
    expect(second).to_have_css("border-top-color", selected)
    expect(second).to_have_attribute("aria-pressed", "true")
    expect(everyone).not_to_have_css("background-color", "rgb(54, 34, 28)")
    group.click()
    expect(first).to_have_css("background-color", "rgb(54, 34, 28)")
    everyone.click()
    install(page, """
        #channel-sidebar, .side-panel { background: #1c1312; }
        .side-panel-header { background: #482216; }
    """, chat=True)
    page.evaluate("() => setSidePanelOpen('settings', true)")
    expect(page.locator("#settings-bar")).to_be_visible()
    expect(page.locator("#settings-bar")).to_have_css("background-color", "rgb(28, 19, 18)")
    expect(page.locator("#settings-bar .side-panel-header")).to_have_css("background-color", "rgb(72, 34, 22)")
    page.evaluate("() => setSidePanelOpen('settings', false)")


def check_skins(page, kind, targets):
    # Use the same dialog for a standalone window and the suite's inline panel.
    page.wait_for_function("!document.querySelector('#pack-preset').disabled")
    page.evaluate("document.querySelector('#theme-packs').showModal()")
    preset = page.locator("#pack-preset")
    expect(preset.locator("option")).to_have_text(["Default", "Graphite", "Linen", "Lagoon", "Blueprint", "Iris"])
    preset.select_option("Lagoon")
    assert "#00252e" in page.evaluate("suitePacks.current()")
    preset.select_option("")
    assert page.evaluate("suitePacks.current()") == ""
    report = page.evaluate("""targets => {
        const get = id => document.querySelector('#pack-' + id);
        const names = Array.from(get('preset').options, option => option.value).filter(Boolean);
        const variants = new Set();
        const sheets = document.adoptedStyleSheets.length;
        const results = [];
        const rgb = value => value.match(/\\d+/g).slice(0,3).map(Number);
        function luminance(value) {
            const [r,g,b] = rgb(value).map(n => n / 255).map(
                x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4);
            return r * .2126 + g * .7152 + b * .0722 + .05;
        }
        for (const skin of names) {
            get('preset').value = skin;
            get('preset').dispatchEvent(new Event('change'));
            variants.add(suitePacks.current());
            if (document.adoptedStyleSheets.length !== sheets + 1) throw Error('Leaked sheet');
            for (const selector of targets.slice(0,3)) {
                const style = getComputedStyle(document.querySelector(selector));
                const ratio = luminance(style.color) / luminance(style.backgroundColor);
                if (Math.max(ratio, 1 / ratio) < 4.5) results.push([skin,selector,ratio]);
            }
        }
        return [variants.size, results];
    }""", targets)
    assert report == [5, []], (kind, report)
    preset.select_option("Blueprint")
    source = page.evaluate("suitePacks.current()")
    assert "font-family: mono" in source and "#0e121c" in source
    page.locator("#pack-close").click()
    page.wait_for_function("css => suitePacks.current() === css", arg=source)
    key = ("aichat" if kind == "chat" else "termgrid") + "-theme-packs-v1"
    page.evaluate("key => window.dispatchEvent(new StorageEvent('storage',{key}))", key)
    page.wait_for_function("!document.querySelector('#pack-preset').disabled")
    assert page.evaluate("suitePacks.current()") == source
    page.evaluate("document.querySelector('#theme-packs').showModal()")
    preset.select_option("")
    assert page.evaluate("suitePacks.current()") == ""
    page.locator("#pack-close").click()
    if kind == "grid":
        page.locator('[data-action="settings"]').first.click()
        settings = page.locator(".suite-settings:visible")
        settings.locator("nav button").filter(has_text="Themes").first.click()
        settings.locator(".theme-options").get_by_text("Iris", exact=True).click()
        expect(settings.locator(".suite-page")).to_have_css("background-color", "rgb(252, 248, 255)")
        page.reload()
        page.wait_for_function("window.suitePacks?.current().includes('#fcf8ff')")
        page.wait_for_selector(".tile")
        page.evaluate("document.querySelector('#theme-packs').showModal()")
        page.locator("#pack-preset").select_option("")
        page.locator("#pack-close").click()
    return source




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
    page.route("**/api/theme-packs", lambda route: route.fulfill(json=[]))
    if chat:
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
    exported = check_skins(page, kind, targets)
    if kind in ("chat", "standalone"):
        page.evaluate("document.querySelector('#theme-packs').showModal()")
        page.locator("#pack-editor").click()
        expect(page.frame_locator(".theme-editor-view iframe").locator("#picture")).to_be_visible()
        page.get_by_role("button", name="Close Theme Editor").click()
        expect(page.locator("#theme-packs")).to_be_visible()
        page.locator("#pack-close").click()
    panel, target = {
        "chat": ("room", "#app"),
        "grid": ("terminals", ".tile .terminal"),
    }.get(kind, ("form", ".team-wizard .sheet"))
    wallpaper = (
        f".wallpaper-{panel} " + "{ background-image: url(data:image/gif;base64,"
        "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==); --opacity: 43%; --fit: tile; --blur: 2; }"
    )
    image = wallpaper.split("background-image: ")[1].split(");")[0] + ")"
    shared = (
        ".wallpaper-teambuilder, .wallpaper-termgrid, .wallpaper-room "
        "{ background-image: var(--wallpaper); --opacity: 43%; --fit: tile; --blur: 2; }"
        ".ui-theme { --wallpaper: " + image + "; }"
    )
    root = {"chat": "#app", "grid": "body", "standalone": ".team-wizard", "embedded": ".team-wizard"}[kind]
    install(page, shared, chat)
    assert page.locator(root).first.evaluate("""el => {
        const s = getComputedStyle(el, '::before');
        return s.opacity === '0.43' && s.backgroundImage.includes('data:image/gif');
    }""")
    install(page, wallpaper, chat)
    if chat:
        expect(page.locator("#content-area")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        expect(page.locator("#content-area")).to_have_css("background-image", "none")
    assert page.locator(target).first.evaluate("""el => {
        const s = getComputedStyle(el, '::before');
        return [s.opacity, s.filter, s.backgroundRepeat];
    }""") == ["0.43", "blur(2px)", "repeat"]
    whole = wallpaper.replace(".wallpaper-terminals", ".wallpaper-termgrid").replace(
        ".wallpaper-form", ".wallpaper-teambuilder")
    install(page, whole, chat)
    assert colors(page, targets[:1])[0].endswith(" / 0.8)")
    if chat:
        page.locator('#messages').evaluate('''el => {
            const bubble = document.createElement('div');
            bubble.className = 'chat-bubble';
            el.append(bubble);
        }''')
        bubble = page.locator('#messages .chat-bubble').last
        expect(bubble).to_have_css("opacity", "1")
        assert bubble.evaluate("el => getComputedStyle(el).backgroundColor").endswith(' / 0.95)')
        for fill, expected in [('#123456', 'rgb(18, 52, 86)'),
                               ('rgba(18,52,86,0.98)', 'rgba(18, 52, 86, 0.98)'),
                               ('transparent', 'rgba(0, 0, 0, 0)')]:
            install(page, whole + '.chat-bubble {background-color:' + fill + ';}', chat)
            expect(bubble).to_have_css('background-color', expected)
        bubble.evaluate('el => el.remove()')
    explicit = ".ui-header { --ui-paper: #234567; } .ui-panel {background: #abcdef;}"
    for source in (explicit + whole, whole + explicit):
        install(page, source, chat)
        assert colors(page, targets[:2]) == ["rgb(35, 69, 103)", "rgb(171, 205, 239)"], kind
    install(page, whole + "header, .topbar, .mast {background-image: linear-gradient(red, blue);}", chat)
    expect(page.locator(targets[0]).first).to_have_css("background-image", "linear-gradient(rgb(255, 0, 0), rgb(0, 0, 255))")
    install(page, wallpaper.replace("--blur: 2", "--blur: 999"), chat)
    assert "Could not restore" in page.locator("#pack-status").text_content()
    for mode in ("light", "dark") if chat else ("day", "night"):
        page.evaluate("mode => document.documentElement.dataset.theme = mode", mode)
        baseline = colors(page, targets)
        if chat:
            check_chat_controls(page)
        for name in ["Default", "Aurora"] + (["Midnight-Lake"] if mode in ("night", "dark") else []):
            install(page, (ROOT / f"static/design/{name}.css").read_text(encoding="utf-8"), chat)
            assert page.locator("#pack-list li:has([aria-pressed=true]) span").text_content() == "test", name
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
        install(page, """
            .app-aichat .ui-header { --ui-paper: #172839; }
            .app-teambuilder .ui-header { --ui-paper: #394a6b; }
            .app-termgrid .ui-header { --ui-paper: #28394a; }
            .ui-header { --ui-paper: #394a5b; }
        """, chat)
        expected = "rgb(23, 40, 57)" if chat else "rgb(40, 57, 74)"
        if kind in ("embedded", "standalone"):
            expected = "rgb(57, 74, 107)"
        assert colors(page, targets[:1]) == [expected], kind
        install(page, exported, chat)
        assert page.evaluate("suitePacks.current()") == exported
        for invalid in [
            ".app-other .ui-header {color: red}",
            ".app-aichat body {color: red}",
            ".app-settings .ui-control {position:fixed}",
            ".app-mydash .ui-panel {background:url(https://example.org)}",
            ".ui-header {--ui-paper: url(https://example.org)}",
            ".ui-theme {--ui-sans: url(https://example.org)}",
            ".chat-bubble {padding: 500px}",
            ".job-card {border-radius: -2px}",
            ".terminal {padding: 8px}",
            ".ui-pill {display: none}",
            ".msg-text {font-family: arbitrary}",
            ".chat-bubble {box-shadow: 0 0 0 900px red}",
            ".wallpaper-room {background-image:var(--wallpaper)}",
            ".ui-theme {--wallpaper:url(https://example.org)}",
            shared.replace(".wallpaper-room", ".wallpaper-teambuilder"),
            shared.replace(".wallpaper-room", ".ui-panel"),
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
    page.locator("#editor").fill(PACK + "\n.app-aichat .ui-header { --ui-paper: #345678; }")
    page.wait_for_function("() => assets.packs[0].includes('#132938')", timeout=5000)
    for i, target in enumerate([".topbar", ".mast", "#app > header"]):
        page.locator("nav button").nth(i).click()
        expected = "rgb(52, 86, 120)" if i == 2 else "rgb(19, 41, 56)"
        header = page.frame_locator("iframe").locator(target)
        expect(header).to_have_css("background-color", expected)
        page.locator("#mode").click()
        expect(header).to_have_css("background-color", expected)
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
