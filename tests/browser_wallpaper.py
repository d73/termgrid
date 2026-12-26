"""Run python -m tests.browser_wallpaper from TermGrid."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(browser, path):
    page = browser.new_page(viewport={"width": 1480, "height": 860})
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(path.as_uri())
    page.wait_for_function("window.frames[0].document.querySelector('.terminal')")
    png = page.evaluate("""() => {
        const c = document.createElement('canvas'), g = c.getContext('2d');
        g.fillStyle = '#e53552'; g.fillRect(0,0,300,150);
        g.fillStyle = '#317ad8'; g.fillRect(100,0,200,150);
        return c.toDataURL();
    }""")
    import base64

    grouped = (".wallpaper-teambuilder, .wallpaper-termgrid {\n"
               f"  background-image: url({png});\n"
               "  --fit: fill; --opacity: 65; --blur: 0;\n}")
    page.locator("#file").set_input_files(dict(name="Both.css", mimeType="text/css", buffer=grouped.encode()))
    expect(page.locator("#editor")).to_have_value(grouped.replace(png, "picture-1"))
    expect(page.locator("#opacity")).to_have_value("65")
    page.locator("#wall-preview").click()
    assert page.frame_locator("iframe").locator("body").evaluate(
        "el => getComputedStyle(el,'::before').backgroundImage") == "none"
    page.locator("#wall-preview").click()
    for field, limit in [("#opacity", 100), ("#blur", 24)]:
        box = page.locator(field)
        expect(box).to_have_attribute("type", "text")
        original = box.input_value()
        for invalid in ["", "abc", str(limit + 1)]:
            box.fill(invalid)
            box.blur()
            expect(box).to_have_value(original)
    page.locator("#opacity").fill("48")
    with page.expect_download() as saved:
        page.locator("#download").click()
    split = saved.value.path().read_bytes()
    assert split.count(b"data:image/png") == 1 and split.count(b"var(--wallpaper-1)") == 2
    page.reload()
    page.locator("#file").set_input_files(dict(name="Split.css", mimeType="text/css", buffer=split))
    expect(page.locator("#opacity")).to_have_value("48")
    page.locator("nav button").nth(1).click()
    expect(page.locator("#opacity")).to_have_value("65")
    page.locator("#remove-image").click()
    assert ".wallpaper-termgrid" in page.locator("#editor").input_value()
    assert ".wallpaper-teambuilder" not in page.locator("#editor").input_value()
    page.reload()
    page.wait_for_function("window.frames[0].document.querySelector('.terminal')")
    page.locator("#panel").select_option("terminals")
    page.locator("#upload").set_input_files(
        dict(name="pic.png", mimeType="image/png", buffer=base64.b64decode(png.split(",")[1]))
    )
    expect(page.locator("#remove-image")).to_be_enabled()
    page.locator("#fit").select_option("fit")
    page.locator("#opacity").fill("72")
    page.locator("#blur").fill("4")

    def style(selector):
        return (
            page.frame_locator("iframe")
            .locator(selector)
            .first.evaluate("""el => {
          const s=getComputedStyle(el,'::before');
          return [s.backgroundSize,s.backgroundRepeat,s.opacity,s.filter,s.backgroundImage.startsWith('url(')];
        }""")
        )

    assert style(".terminal") == ["contain", "no-repeat", "0.72", "blur(4px)", True], style(".terminal")
    for index, name, root, child in [
        (0, "termgrid", "body", ".tile"),
        (1, "teambuilder", ".team-wizard", ".rail"),
    ]:
        if index:
            page.locator("nav button").nth(index).click()
        page.frame_locator("iframe").locator(child).first.wait_for()
        page.locator("#panel").select_option(name)
        page.locator("#upload").set_input_files(
            dict(name="whole.png", mimeType="image/png", buffer=base64.b64decode(png.split(",")[1]))
        )
        expect(page.locator("#remove-image")).to_be_enabled()
        page.locator("#fit").select_option("stretch")
        layer = style(root)
        assert layer[0] == "100% 100%" and layer[4], layer
        expect(page.frame_locator("iframe").locator(child).first).to_have_css(
            "background-color", "rgb(52, 86, 120)" if index else "rgb(25, 30, 34)"
        )
        if not index:
            assert style(".terminal")[0] == "contain"
            draft = page.locator("#editor").input_value()
            page.locator("#wall-preview").click()
            header = page.frame_locator("iframe").locator(".topbar")
            expect(header).to_have_css("background-color", "rgb(25, 30, 34)")
            assert page.locator("#editor").input_value() == draft
            page.locator("#wall-preview").click()
            expect(header).to_have_css("background-color", "rgb(25, 30, 34)")
            page.locator("#editor").fill(draft.replace("rgb(25 30 34 / 100%)", "#345678"))
            expect(header).to_have_css("background-color", "rgb(52, 86, 120)")
            assert style("body")[4]
    page.locator("nav button").nth(2).click()
    page.frame_locator("iframe").locator("#content-area").wait_for()
    page.frames[1].evaluate(
        """uri=>{
        const dt=new DataTransfer();
        const pixels=Uint8Array.from(atob(uri.split(',')[1]),c=>c.charCodeAt(0));
        dt.items.add(new File([pixels],'test.png',{type:'image/png'}));
        window.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,cancelable:true}));
    }""",
        png,
    )
    expect(page.locator("#remove-image")).to_be_enabled()
    page.locator("#fit").select_option("tile")
    assert style("#app")[:2] == ["auto", "repeat"]
    assert style("#app")[4]
    for panel, color in [("#app > header", "rgb(52, 86, 120)"),
                         ("#channel-bar", "rgb(32, 38, 43)"),
                         ("#content-area", "rgba(0, 0, 0, 0)")]:
        surface = page.frame_locator("iframe").locator(panel)
        expect(surface).to_have_css("background-color", color)
        expect(surface).to_have_css("background-image", "none")
    page.locator("#panel").select_option("header")
    page.locator("#upload").set_input_files(
        dict(name="header.png", mimeType="image/png", buffer=base64.b64decode(png.split(",")[1]))
    )
    expect(page.locator("#remove-image")).to_be_enabled()
    assert style("#app > header")[4] and style("#app")[4]
    page.locator("#remove-image").click()
    assert not style("#app > header")[4] and style("#app")[4]
    page.locator("#panel").select_option("channels")
    page.locator("#upload").set_input_files(
        dict(name="pic.png", mimeType="image/png", buffer=base64.b64decode(png.split(",")[1]))
    )
    expect(page.locator("#remove-image")).to_be_enabled()
    page.locator("#fit").select_option("stretch")
    assert style("#channel-sidebar")[0] == "100% 100%"
    with page.expect_download() as download:
        page.locator("#download").click()
    source = download.value.path().read_bytes()
    assert source.count(b"data:image/png") == 1
    page.reload()
    page.locator("#file").set_input_files(dict(name="Saved.css", mimeType="text/css", buffer=source))
    expect(page.locator("#remove-image")).to_be_enabled()
    page.locator("#panel").select_option("terminals")
    expect(page.locator("#blur")).to_have_value("4")
    page.locator("#remove-image").click()
    assert ".wallpaper-terminals" not in page.locator("#editor").input_value()
    assert ".wallpaper-room" in page.locator("#editor").input_value()
    page.locator("#upload").set_input_files(dict(name="bad.png", mimeType="image/png", buffer=b"bad"))
    expect(page.locator("#msg")).to_contain_text("decode")
    # Edit directly with the keyboard while another product is visible.
    code = page.locator("#editor")
    code.fill(".status-label { color: #112233; }")
    page.locator("nav button").first.click()
    code.evaluate("el => { el.focus(); const i = el.value.indexOf('112233'); el.setSelectionRange(i, i+6); }")
    page.keyboard.insert_text("ff1122")
    expect(page.frame_locator("iframe").locator(".status-label").first).to_have_css("color", "rgb(255, 17, 34)")
    assert not errors, errors
    page.close()
    print("PASS", path)


def check_terminal_css(browser, path, pack=None):
    page = browser.new_page()
    page.set_default_timeout(7000)
    page.goto(path.as_uri())
    terminal = page.frame_locator("iframe").locator(".terminal").first
    terminal.wait_for()
    page.locator("#panel").select_option("terminals")
    page.locator("#file").set_input_files(pack or ROOT / "../themes/user-created/Midnight-Lake.css")
    remove = page.locator("#remove-image")
    expect(remove).to_be_enabled()
    assert terminal.evaluate("el => getComputedStyle(el).backgroundImage.includes('url(')")
    remove.click()
    expect(remove).to_be_disabled()
    assert not terminal.evaluate("el => getComputedStyle(el).backgroundImage.includes('url(')")
    code = page.locator('#editor')
    draft = code.input_value()
    assert 'rgb(16 36 53 / 90.196%)' in draft
    code.fill(draft.replace('rgb(16 36 53 / 90.196%)', 'rgb(16 36 53 / 75%)'))
    with page.expect_download() as saved:
        page.locator("#download").click()
    css = saved.value.path().read_bytes()
    assert b"rgb(16 36 53 / 75%)" in css
    assert b".managed-view" in css and b"#timeline" in css and b"data:image/" in css
    page.reload()
    terminal.wait_for()
    page.locator("#file").set_input_files(dict(name="Edited.css", mimeType="text/css", buffer=css))
    expect(page.locator("#msg")).to_contain_text("Edited.css")
    page.locator("#panel").select_option("terminals")
    expect(remove).to_be_disabled()
    assert not terminal.evaluate("el => getComputedStyle(el).backgroundImage.includes('url(')")
    page.locator("nav button").nth(2).click()
    chat = page.frame_locator("iframe").locator("#content-area")
    chat.wait_for()
    bubble = page.frame_locator('iframe').locator('.chat-bubble').first
    expect(bubble).to_have_css('background-color', 'rgba(16, 36, 53, 0.75)')
    assert chat.evaluate("el => getComputedStyle(el).backgroundImage.includes('url(')")
    page.close()
    print("PASS grouped terminal image", pack or "Midnight Lake")


def check_workspace(browser):
    from urllib.parse import urlparse

    from fastapi.testclient import TestClient

    from backend.app_factory import create_app
    from tests.browser_fixture import serve_browser_files

    with serve_browser_files(ROOT) as url:
        port = urlparse(url).port
        app = create_app()
        app.state.termgrid.port = port
        page = browser.new_page()
        page.set_default_timeout(4500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "console",
            lambda m: (
                errors.append(m.text)
                if "Content Security Policy" in m.text
                and ("Theme-Editor" in m.text or "Theme-Editor" in m.location["url"])
                else None
            ),
        )
        client = TestClient(app, base_url=url, client=("127.0.0.1", 4321))

        def serve(route):
            response = client.get(urlparse(route.request.url).path)
            route.fulfill(body=response.content, headers=dict(response.headers), status=response.status_code)

        page.route("**/static/index.html*", serve)
        page.route("**/static/design/Theme-Editor.html", serve)
        page.route("**/api/theme-packs", lambda r: r.fulfill(json=[]))
        page.goto(url + "/static/index.html?mock=1")
        page.wait_for_selector(".tile")
        page.locator("[data-action=settings]").first.click()
        page.locator(".suite-settings:visible nav button").filter(has_text="Themes").first.click()
        expect(page.locator("#theme-packs a[download]")).to_have_count(0)
        page.get_by_role("button", name="Edit Default", exact=True).click()
        editor = page.frame_locator(".theme-editor-view iframe")
        expect(editor.frame_locator("iframe").locator(".terminal").first).to_be_visible()
        editor.locator("#editor").fill(".ui-header { color: pink; }")
        page.locator("[data-workspace-index]").first.click()
        expect(page.locator(".theme-editor-view")).to_be_hidden()
        page.locator(".theme-editor-tab").click()
        expect(page.locator(".theme-editor-view")).to_be_visible()
        expect(editor.locator("#editor")).to_have_value(".ui-header { color: pink; }")
        page.get_by_role("button", name="Close Theme Editor").click()
        expect(page.locator(".theme-editor-tab")).to_have_count(0)
        assert not errors, errors
        page.close()
        client.close()
        print("PASS workspace")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for app in [ROOT, ROOT.parent / "aiChat"]:
            check(browser, app / "static/design/Theme-Editor.html")
            check_terminal_css(browser, app / "static/design/Theme-Editor.html")
        check_workspace(browser)
        browser.close()
