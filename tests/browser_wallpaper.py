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
    assert style("#content-area")[:2] == ["auto", "repeat"]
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
    assert source.count(b"data:image/png") == 3
    page.reload()
    page.locator("#file").set_input_files(dict(name="Saved.css", mimeType="text/css", buffer=source))
    expect(page.locator("#blur")).to_have_value("4")
    page.locator("#remove-image").click()
    assert ".wallpaper-terminals" not in page.locator("#editor").input_value()
    assert ".wallpaper-room" in page.locator("#editor").input_value()
    page.locator("#upload").set_input_files(dict(name="bad.png", mimeType="image/png", buffer=b"bad"))
    expect(page.locator("#msg")).to_contain_text("decode")
    assert not errors, errors
    page.close()
    print("PASS", path)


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
        page.locator(".suite-settings:visible nav button").filter(has_text="Appearance").first.click()
        expect(page.locator("#theme-packs a[download]")).to_have_count(0)
        page.locator("#pack-editor").click()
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
        check_workspace(browser)
        browser.close()
