"""Offline theme editor navigation, inspection, and lossless draft editing."""
from base64 import b64encode
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check(browser, path):
    page = browser.new_page(viewport={"width": 1280, "height": 840})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    page.goto(path.as_uri())
    preview = page.frame_locator("iframe")
    source = page.locator("#editor")
    original = source.input_value()
    pane = preview.locator("#consolePane")
    source.fill(original + "\n.terminal { --terminal-background: rgb(14 18 28 / 80%); }")
    expect(pane).to_have_css("background-color", "rgba(14, 18, 28, 0.8)")
    expect(pane.locator(".xterm")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    page.locator("#undo").click()
    expect(source).to_have_value(original)
    # Check a rendered pixel, since a transparent pane can still have opaque parents.
    image = page.evaluate("""() => {
        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#fa298f';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        return canvas.toDataURL();
    }""")
    def sample(view):
        box = view.bounding_box()
        pixel = page.screenshot(clip={"x": int(box["x"]) + 4, "y": int(box["y"]) + 4,
                                      "width": 1, "height": 1})
        rgb = page.evaluate("""async data => {
            const img = new Image();
            img.src = 'data:image/png;base64,' + data;
            await img.decode();
            const ctx = document.createElement('canvas').getContext('2d');
            ctx.drawImage(img, 0, 0);
            return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
        }""", b64encode(pixel).decode())
        return rgb

    managed = preview.locator(".managed-view").first
    wallpaper = f".wallpaper-termgrid {{ background-image: url({image}); --opacity: 100%; }}"
    for cli, conversation in [(80, 80), (100, 0), (0, 100)]:
        source.fill(
            f".terminal {{ --terminal-background: rgb(14 18 28 / {cli}%); }}\n"
            f".ui-content {{ --ui-canvas: rgb(14 18 28 / {conversation}%); }}\n"
            + wallpaper
        )
        for view, opacity in [(pane, cli), (managed, conversation)]:
            color = "rgb(14, 18, 28)" if opacity == 100 else f"rgba(14, 18, 28, {opacity / 100:g})"
            expect(view).to_have_css("background-color", color)
        left, right = sample(pane), sample(managed)
        if cli == conversation:
            assert left == right, (left, right)
            assert abs(left[0] - 61) <= 1, left  # 80% of 14 over 20% of 250
        else:
            assert left == ([14, 18, 28] if cli else [250, 41, 143]), left
            assert right == ([14, 18, 28] if conversation else [250, 41, 143]), right
        page.locator("#undo").click()
        expect(source).to_have_value(original)
    assert page.evaluate("""() => [
        '--terminal-background: rgb(256 18 28 / 80%)',
        '--terminal-background: rgb(14 18 28 / 101%)',
        '--terminal-cursor: rgb(14 18 28 / 80%)'
    ].every(decl => {
        try { validate('.terminal {' + decl + '}'); return false; }
        catch { return true; }
    })""")
    headings = ["Shared", "aiChat", "TermGrid", "Team Builder"]
    positions = [original.index(f"/* {heading} */") for heading in headings]
    assert positions == sorted(positions)
    target = page.locator("#target")
    header = preview.locator(".tile-head").first
    header.hover()
    expect(target).to_contain_text(".tile-head")
    expect(page.locator("#syntax .over").first).to_contain_text(".tile-head")
    expect(page.locator("#syntax .related").first).to_be_attached()
    header.click()
    preview.locator(".tab").first.hover()
    expect(target).to_contain_text("Locked")
    expect(target).to_contain_text(".tile-head")
    assert source.evaluate("el => el.scrollTop") > 0
    page.keyboard.press("Escape")
    expect(page.locator("#release")).to_be_hidden()
    expect(page.locator("#syntax .over")).to_have_count(0)

    preview.locator(".xterm-bg-9").click()
    expect(target).to_contain_text("--terminal-bright-red")
    expect(page.locator("#syntax .over")).to_have_count(1)
    expect(page.locator("#syntax .over")).to_contain_text("--terminal-bright-red")
    page.keyboard.press("Escape")

    for group, selector in [("aiChat", "#send"), ("Team Builder", ".rail"), ("TermGrid", ".tile-head")]:
        page.locator("#sections").get_by_text(group, exact=True).click()
        page.locator("#outline button").filter(has_text=selector).first.click()
        preview.locator(selector).first.click()
        expect(target).to_contain_text(selector)
        page.locator("#release").click()
        expect(source).to_have_value(original)

    page.keyboard.press("Control+f")
    search = page.locator("#find")
    expect(search).to_be_focused()
    search.fill("--terminal-cursor")
    first = source.evaluate("el => el.selectionStart")
    search.press("Enter")
    assert source.evaluate("el => el.selectionStart") > first
    search.press("Escape")
    color = page.locator('#numbers input[title="Change background-color"]').first
    color.evaluate("""el => {el.value='#123456'; el.dispatchEvent(new Event('change'))}""")
    changed = source.input_value()
    assert "rgb(18 52 86 / 100%)" in changed
    page.locator("#undo").click()
    expect(source).to_have_value(original)
    page.locator("#redo").click()
    expect(source).to_have_value(changed)
    page.locator("#modified").click()
    expect(page.locator("#changes .jump")).to_have_count(1)
    page.locator("#changes").get_by_text("Reset", exact=True).click()
    expect(source).to_have_value(original)
    page.locator("#modified").click()

    # Specific product roles beat a later shared rule. Ignore commented rules.
    css = """/* .topbar { color: pink; } */
.app-termgrid .ui-header {
  color: #123456;
}
.ui-header { color: #ffffff; }
"""
    source.fill(css)
    top = preview.locator(".topbar")
    expect(top).to_have_css("color", "rgb(18, 52, 86)")
    top.click(position={"x": 2, "y": 2})
    expect(page.locator("#syntax .over").first).to_contain_text(".app-termgrid")
    assert not page.locator("#syntax .over").filter(has_text="#ffffff").count()
    page.keyboard.press("Escape")
    page.keyboard.press("Control+z")
    expect(source).to_have_value(original)
    page.keyboard.press("Control+y")
    expect(source).to_have_value(css)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for app in ("TermGrid", "aiChat"):
            check(browser, root / app / "static/design/Theme-Editor.html")
            print("PASS", app)
        browser.close()
