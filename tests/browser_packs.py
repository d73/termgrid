"""Run python -m tests.browser_packs [--chat] with the optional sibling aiChat checkout."""
import io
import sys
import re
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from backend.api.theme_packs import theme_router
from tests.browser_fixture import serve_browser_files

ROOT = Path(__file__).resolve().parents[1]


def wav(seconds):
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", ""))
        audio.writeframes(bytes(16000 * seconds))
    return output.getvalue()


def check(page, chat):
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    root = ROOT
    if chat:
        root = ROOT.parent / "aiChat"
        sys.path.insert(0, str(root / "tests/browser"))
        from side_panels import mock_chat_routes
        mock_chat_routes(page, lambda socket: socket.on_message(lambda _: None))
        page.add_init_script("""window.played = [];
            window.Audio = class {
                constructor(src) { this.src = src; Object.seal(this); }
                set currentTime(t) {}
                play() { played.push(this.src.slice(0,30)); return Promise.resolve(); }
                pause() {}
            }""")
    else:
        def instrument(route):
            source = (ROOT / "static/vendor/xterm.js").read_text(encoding="utf-8")
            route.fulfill(content_type="application/javascript", body=source + """
                window.Terminal = class extends window.Terminal {
                    constructor(options) { super(options); window.testTerm = this; }
                };
            """)
        page.route("**/static/vendor/xterm.js", instrument)
        page.add_init_script("""window.played = [];
            window.AudioContext = class {
                createOscillator() { return {}; }
                createGain() { return { gain: {}, connect() {} }; }
                decodeAudioData(data) { return Promise.resolve(data.byteLength); }
                createBufferSource() {
                    return {connect(node) { this.node = node; },
                        start() { played.push([this.buffer, this.node.gain.value]); this.onended(); }};
                }
                close() {}
            };""")
    with serve_browser_files(root) as url, TemporaryDirectory() as directory:
        app = FastAPI()
        app.include_router(theme_router(lambda: Path(directory)))
        client = TestClient(app)

        def theme_request(route):
            request = route.request
            parts = urlsplit(request.url)
            response = client.request(request.method, parts.path + "?" + parts.query, content=request.post_data_buffer)
            route.fulfill(status=response.status_code, content_type="application/json", body=response.content)

        page.route("**/api/theme-packs**", theme_request)
        page.goto(url + "/static/index.html" + ("" if chat else "?mock=1"))
        if chat:
            page.locator("#settings-toggle").click()
            page.locator('[data-section="appearance"] summary').click()
        else:
            page.locator('[data-action="settings"]').click()
        if chat:
            page.locator("[data-theme-packs]").click()
        else:
            page.locator("nav [data-section=themes]").click()
        if "--escape" in sys.argv:
            for key in ['source','preview','header']:
                if not chat and not page.locator('.theme-options').is_visible():
                    if not page.locator('nav [data-section=themes]').is_visible(): page.locator('[data-action=settings]').click()
                    page.locator('nav [data-section=themes]').click()
                if chat and not page.locator('#pack-editor').is_visible(): page.locator('[data-theme-packs]').click()
                page.locator('#pack-editor' if chat else '.theme-row:first-child .theme-action').click()
                ed=page.frame_locator('.theme-editor-view iframe')
                expect(ed.locator('#editor')).to_be_visible()
                if key=='source':
                    ed.locator('#download').click()
                    ed.locator('#theme-name').press('Escape')
                    expect(ed.locator('#save-as')).to_be_hidden()
                    ed.locator('#editor').press('Escape')
                elif key=='preview':
                    ed.frame_locator('iframe').locator('body').press('Escape')
                else: page.locator('.theme-editor-view button').press('Escape')
                expect(page.locator('.theme-editor-view')).to_have_count(0)
                print('PASS',root.name,key)
            return
        if not chat:
            rows = page.locator('.theme-options')
            expect(rows.locator('.theme-action')).to_have_count(6)
            expect(rows.get_by_role('button', name='Delete', exact=False)).to_have_count(0)
            rows.get_by_role('button', name='Edit Blueprint', exact=True).click()
            editor = page.frame_locator('.theme-editor-view iframe')
            blueprint = page.evaluate(
                "async () => (await suitePacks.previewChoice({skin:'Blueprint'})).gridSheet.packSource"
            )
            code = editor.locator('#editor')
            expect(code).to_have_value(re.compile(r'/\* Shared \*/'))
            assert re.sub(r'/\*.*?\*/', '', code.input_value(), flags=re.S) == code.evaluate('(el,css) => visibleOpacity(css)', blueprint)
            assert '/ 100%)' in code.input_value()
            expect(editor.locator('#save')).to_be_disabled()
            assert not page.evaluate('suitePacks.current()')
            page.get_by_role('button', name='Close Theme Editor').click()
            css = '.ui-header { color: #123456; }'
            page.evaluate("css => suitePacks.saveAs('Test custom.css',css)", css)
            custom = Path(directory) / 'theme-packs' / 'Test custom.css'
            rows.get_by_role('button', name='Edit Test custom', exact=True).click()
            expect(editor.locator('#editor')).to_have_value(css)
            expect(editor.locator('#save')).to_be_enabled()
            css = '.ui-header { color: #654321; }'
            code.fill(css)
            editor.locator('#save').click()
            expect(editor.locator('#save')).to_be_enabled()
            assert custom.read_text() == css
            assert not page.evaluate('suitePacks.current()')
            page.get_by_role('button', name='Close Theme Editor').click()
            expect(rows.locator('[aria-pressed=true]')).to_have_text('Default')
            rows.get_by_text('Test custom', exact=True).click()
            expect(rows.locator('[aria-pressed=true]')).to_have_text('Test custom')
            page.wait_for_function('css => suitePacks.current() === css', arg=css)
            delete = rows.get_by_role('button', name='Delete Test custom', exact=True)
            page.once('dialog', lambda d: d.dismiss())
            delete.click()
            assert custom.read_text() == css
            page.once('dialog', lambda d: d.accept())
            delete.click()
            expect(delete).to_have_count(0)
            expect(rows.locator('[aria-pressed=true]')).to_have_text('Default')
            assert not custom.exists()
            page.locator('[data-theme-packs]').click()
        target = page.locator("header" if chat else ".topbar").first
        before = target.evaluate("el => getComputedStyle(el).backgroundImage")
        preset = page.locator("#pack-preset")
        preset.select_option("Graphite")
        graphite = page.evaluate("suitePacks.current()")
        page.locator("#pack-editor").click()
        editor = page.frame_locator(".theme-editor-view iframe")
        code = editor.locator("#editor")
        expect(code).to_have_value(re.compile(r'/\* Shared \*/'))
        assert re.sub(r'/\*.*?\*/', '', code.input_value(), flags=re.S) == code.evaluate(
            "(el, css) => visibleOpacity(css)", graphite)
        expect(editor.locator("#packs")).to_have_count(0)
        expect(editor.locator("#save")).to_be_disabled()
        expect(editor.locator("#save + #download")).to_have_count(1)
        css = ".ui-header { background-color: #112233; }"
        editor.locator("#editor").fill(css)
        for name in ("Graphite Night", "Second"):
            editor.locator("#download").click()
            editor.locator("#theme-name").fill(name)
            editor.locator("#save-as button[type=submit]").click()
            expect(editor.locator("#save-as")).to_be_hidden()
            assert (Path(directory) / "theme-packs" / (name + ".css")).read_text() == css
        replacement = css.replace("112233", "334455")
        editor.locator("#editor").fill(replacement)
        editor.locator("#download").click()
        editor.locator("#theme-name").fill("second.css")
        page.once("dialog", lambda dialog: dialog.dismiss())
        editor.locator("#save-as button[type=submit]").click()
        expect(editor.locator("#save-as [role=alert]")).to_contain_text("already exists")
        second = Path(directory) / "theme-packs" / "Second.css"
        assert second.read_text() == css
        page.once("dialog", lambda dialog: dialog.accept())
        editor.locator("#save-as button[type=submit]").click()
        expect(editor.locator("#save-as")).to_be_hidden()
        assert second.read_text() == replacement
        expect(editor.locator("#save")).to_be_enabled()
        code.fill(css)
        code.press("Control+s")
        expect(editor.locator("#save")).to_be_enabled()
        assert second.read_text() == css
        editor.locator("#file").set_input_files(
            {"name": "Second.css", "mimeType": "text/css", "buffer": replacement.encode()}
        )
        expect(editor.locator("#save")).to_be_disabled()
        assert second.read_text() == css
        page.get_by_role("button", name="Close Theme Editor").click()
        if not chat:
            page.locator('[data-theme-packs]').click()
        assert page.evaluate("suitePacks.current()") == graphite
        page.get_by_role("button", name="Select Graphite Night").click()
        expect(page.locator("#pack-list [aria-pressed=true]")).to_have_text("✓ Active")
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Remove Second").click()
        expect(page.locator("#pack-list li")).to_have_count(1)
        assert page.evaluate("suitePacks.current()") == css
        page.locator("#pack-editor").click()
        expect(editor.locator("#editor")).to_have_value(".ui-header { background-color: rgb(17 34 51 / 100%); }")
        editor.locator("#editor").fill(replacement)
        editor.locator("#download").click()
        editor.locator("#theme-name").fill("Graphite Night")
        page.once("dialog", lambda dialog: dialog.accept())
        editor.locator("#save-as button[type=submit]").click()
        expect(editor.locator("#save-as")).to_be_hidden()
        assert page.evaluate("suitePacks.current()") == replacement
        code.fill(css)
        editor.locator("#save").click()
        expect(editor.locator("#save")).to_be_enabled()
        assert page.evaluate("suitePacks.current()") == css
        assert (Path(directory) / "theme-packs" / "Graphite Night.css").read_text() == css
        page.get_by_role("button", name="Close Theme Editor").click()
        if not chat:
            page.locator('[data-theme-packs]').click()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Remove Graphite Night").click()
        expect(page.locator("#pack-list li")).to_have_count(0)
        assert page.evaluate("suitePacks.current()") == ""
        picker = page.locator("#pack-file")
        # Build the boundary cases in Chromium to avoid transferring 20 MiB over Playwright.
        def upload_large(extra):
            picker.evaluate("""(input, extra) => {
                const start = 'header, .topbar {background-image:url("data:image/png;base64,';
                const end = '");}';
                const length = 10 * 1024 * 1024 - start.length - end.length;
                const data = new DataTransfer();
                const png = document.createElement('canvas').toDataURL().split(',')[1].replace(/=+$/, '');
                const parts = [start, png.padEnd(length - length % 4, 'A'), end, ' '.repeat(length % 4 + extra)];
                data.items.add(new File(parts, 'Large.css', {type:'text/css'}));
                input.files = data.files;
                input.dispatchEvent(new Event('change'));
            }""", extra)

        upload_large(1)
        expect(page.locator("#pack-status")).to_contain_text("10 MiB")
        upload_large(0)
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        page.locator("#pack-apply").click()
        expect(page.locator("#pack-list li:has([aria-pressed=true]) span")).to_have_text("Large")
        installed = Path(directory) / "theme-packs" / "Large.css"
        assert installed.stat().st_size == 10 * 1024 * 1024
        page.reload()
        expect(page.locator("#pack-list li:has([aria-pressed=true]) span")).to_have_text("Large")
        assert page.evaluate("suitePacks.current().length") == 10 * 1024 * 1024
        if chat:
            if page.locator("#settings-toggle").get_attribute("aria-expanded") != "true":
                page.locator("#settings-toggle").click()
            if not page.locator('[data-section="appearance"][open]').count():
                page.locator('[data-section="appearance"] summary').click()
        else:
            page.locator('[data-action="settings"]').click()
        if chat:
            page.locator("[data-theme-packs]").click()
        else:
            page.locator("nav [data-section=themes]").click()
            page.locator("[data-theme-packs]").click()
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#pack-list li:has([aria-pressed=true]) button:last-child").click()
        expect(page.locator("#pack-list li")).to_have_count(0)
        assert not installed.exists()
        picker.set_input_files(ROOT / "../themes/pre-installed/Default.css")
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        page.locator("#pack-cancel").click()
        original = page.evaluate("document.documentElement.dataset.theme")
        day, night = ("light", "dark") if chat else ("day", "night")
        def switch(mode):
            page.evaluate("mode => document.documentElement.dataset.theme = mode", mode)
        switch(day)
        warning = page.locator("#pack-conflict")
        pack = {"name": "Sky.css", "mimeType": "text/css",
                "buffer": b"/* Theme-Mode: night */ header, .topbar {background-color:#123456;}"}
        picker.set_input_files(pack)
        expect(warning).to_contain_text("Sky theme does not support day mode")
        warning.get_by_label("Do not ask again").check()
        warning.get_by_text("Disable, enable later", exact=True).click()
        page.locator("#pack-apply").click()
        expect(page.locator("#pack-mode")).to_contain_text("Disabled")
        switch(night)
        expect(target).to_have_css("background-color", "rgb(18, 52, 86)")
        switch(day)
        expect(page.locator("#pack-mode")).to_contain_text("Disabled")
        expect(warning).to_be_hidden()
        page.locator("#pack-reset").click()
        warning.get_by_text("Keep enabled", exact=True).click()
        expect(target).to_have_css("background-color", "rgb(18, 52, 86)")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#pack-list li:has([aria-pressed=true]) button:last-child").click()
        switch(night)
        picker.set_input_files(dict(pack, name="Day.css", buffer=pack["buffer"].replace(b"night", b"day")))
        expect(warning).to_contain_text("Day theme does not support night mode")
        warning.get_by_text("Keep enabled", exact=True).click()
        page.locator("#pack-cancel").click()
        picker.set_input_files(root / "../themes/user-created/Midnight-Lake.css")
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        sample = page.locator("#content-area" if chat else ".terminal").first
        assert sample.evaluate("node => getComputedStyle(node).backgroundImage.includes('data:image/webp')")
        if chat:
            expect(sample).to_have_css("background-size", "cover, cover")
            expect(sample).to_have_css("background-position", "50% 50%, 50% 50%")
            panels = page.locator("#channel-sidebar, .side-panel, #chat-composer")
            expect(panels).to_have_count(8)
            # Midnight Lake explicitly paints its panels over the shared image.
            viewport = page.viewport_size
            for width in (viewport["width"], 640):
                page.set_viewport_size({"width": width, "height": 720})
                assert panels.evaluate_all("""nodes => nodes.every(node =>
                    getComputedStyle(node).backgroundColor === 'rgb(16, 36, 53)')""")
            page.set_viewport_size(viewport)
            for selector in ("#timeline", "#messages", "#main-job-view"):
                expect(page.locator(selector)).to_have_css("background-image", "none")
                expect(page.locator(selector)).to_have_css("background-color", "rgba(0, 0, 0, 0)")
        page.locator("#pack-cancel").click()
        if chat:
            expect(sample).to_have_css("background-image", "none")
        switch(original)

        picker.set_input_files(ROOT / "../themes/pre-installed/Aurora.css")
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        assert "gradient" in target.evaluate("el => getComputedStyle(el).backgroundImage")
        if chat:
            expect(page.locator("#input")).to_have_css("background-color", "rgb(11, 28, 44)")
        else:
            expect(page.locator(".terminal").first).to_have_css("--terminal-base", "#0b1c2c")
            assert page.evaluate("testTerm.options.theme.cursor") == "#74e5cc"
            assert page.evaluate("testTerm.options.theme.brightBlue") == "#8dcaff"
        page.locator("#pack-cancel").click()
        expect(target).to_have_css("background-image", before)
        picker.set_input_files({
            "name": "Opacity.css", "mimeType": "text/css",
            "buffer": b""".terminal {
                --terminal-background: rgb(14 18 28 / 80%);
                --terminal-foreground: #e1efff;
                --terminal-cursor: #44e7fc;
                --terminal-selection-background: #20303b;
            }""",
        })
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        if not chat:
            pane = page.locator(".tile .terminal:not(.xterm)").first
            expect(pane).to_have_css("background-color", "rgba(14, 18, 28, 0.8)")
            expect(pane.locator(".xterm")).to_have_css("background-color", "rgba(0, 0, 0, 0)")
            for selector in [".grid", ".tile"]:
                parent = page.locator(selector).filter(has=page.locator(".terminal:not(.xterm)")).first
                expect(parent).to_have_css("background-color", "rgba(0, 0, 0, 0)")
            theme = page.evaluate("testTerm.options.theme")
            assert theme["background"] == "#00000000"
            assert theme["foreground"] == "#e1efff"
            assert theme["cursor"] == "#44e7fc"
            assert theme["selectionBackground"] == "#20303b"
        page.locator("#pack-cancel").click()
        png = page.evaluate("document.createElement('canvas').toDataURL()")
        image_css = 'header, .topbar {background-image: url("' + png + '");}'
        picker.set_input_files({"name": "image.css", "mimeType": "text/css", "buffer": image_css.encode()})
        expect(page.locator("#pack-status")).to_contain_text("Previewing")
        assert png in target.evaluate("el => getComputedStyle(el).backgroundImage")
        page.locator("#pack-cancel").click()
        for rule in ["font-size:44px", "position:fixed", "onclick:alert(1)",
                     "background:url(https://example.org/a)", "color:var(--x)", "padding:10px"]:
            picker.set_input_files({"name": "bad.css", "mimeType": "text/css",
                                    "buffer": ("header, .topbar {color:red;" + rule + "}").encode()})
            expect(page.locator("#pack-status")).not_to_be_empty()
            expect(page.locator("#pack-apply")).to_be_hidden()
            expect(target).to_have_css("background-image", before)
        picker.set_input_files(ROOT / "../themes/pre-installed/Aurora.css")
        page.locator("#pack-apply").click()
        if chat:
            page.locator("#pack-close").click()
            page.locator('[data-section="alerts"] summary').click()
            page.locator("[data-sound-packs]").click()
        else:
            page.locator("#pack-close").click()
            page.locator("nav [data-section=sounds]").click()
            expect(page.locator(".suite-settings #sound-packs")).to_have_count(0)
            # Exercise the legacy local audio service without exposing it in Settings.
            page.locator("#sound-packs").evaluate("dialog => dialog.showModal()")
        clip = page.locator("#sound-packs input")
        status = page.locator("#sound-packs [role=status]")
        if chat:
            clip.set_input_files(root / "static/sounds/click.mp3")
            expect(status).to_contain_text("installed")
            page.locator("#sound-reset").click()
            expect(page.locator("#sound-name")).to_have_text("Original sound")
        for name, data, hint in [
            ("big.wav", bytes(524289), "512 KiB"), ("long.wav", wav(6), "5 seconds"),
            ("fake.mp3", wav(1), "matching extension"), ("good.wav", wav(1), "installed"),
        ]:
            clip.set_input_files({"name": name, "mimeType": "audio/wav", "buffer": data})
            expect(status).to_contain_text(hint)
        if chat:
            page.evaluate("""() => {
                alertControls.playNotificationSound('default');
                alertControls.applyAwayMute({away:{on:true},ui_prefs:{mute_sounds_while_away:true}});
                alertControls.playNotificationSound('default');
            }""")
            played = page.evaluate("played")
            assert len(played) == 1 and played[0].startswith("data:audio/wav"), played
        else:
            page.evaluate("""async () => {
                const { store } = await import('/static/workspace-store.js');
                const ring = () => new Promise(resolve => testTerm.write('\\x07', resolve));
                store.state.settings.attentionAlert = 'mute';
                await ring();
                store.state.settings.attentionAlert = 'bell';
                await ring();
            }""")
            assert page.evaluate("played") == [[len(wav(1)), 0.04]]
        page.reload()
        page.wait_for_function("localSounds.get(document.querySelector('#sound-slot').value) != null")
        expect(page.locator("#pack-list li:has([aria-pressed=true]) span")).to_have_text("Aurora")
        assert "gradient" in target.evaluate("el => getComputedStyle(el).backgroundImage")
        if chat:
            if page.locator("#settings-toggle").get_attribute("aria-expanded") != "true":
                page.locator("#settings-toggle").click()
            if not page.locator('[data-section="appearance"][open]').count():
                page.locator('[data-section="appearance"] summary').click()
        else:
            page.locator('[data-action="settings"]').click()
        if chat:
            page.locator("[data-theme-packs]").click()
        else:
            page.locator("nav [data-section=themes]").click()
            page.locator("[data-theme-packs]").click()
        page.locator("#pack-preset").select_option("")
        expect(target).to_have_css("background-image", before)
        page.get_by_role("button", name="Select Aurora").click()
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#pack-list li:has([aria-pressed=true]) button:last-child").click()
        expect(page.locator("#pack-list li")).to_have_count(0)
        expect(target).to_have_css("background-image", before)
        assert not errors, errors
        print("PASS", root.name)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        check(browser.new_page(), False)
        if "--chat" in sys.argv:
            check(browser.new_page(), True)
        browser.close()
