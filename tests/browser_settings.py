"""Headless coverage for the Settings dialog, using mock transport only."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


def check_native_settings(browser, url):
    # Each WebView2 workspace has a separate document in the same profile.
    context = browser.new_context()
    context.set_default_timeout(5000)
    context.add_init_script("""window.chrome ??= {};
        window.chrome.webview = {
          addEventListener(_, fn) { window.deliver = fn; },
          postMessage(msg) { window.lastMessage = msg; }
        };
        const workspaces = ['one', 'two'].map(id => ({id, name:id, host:'webview2', layout:{}}));
        localStorage.setItem('termgrid-mock-settings', JSON.stringify({workspaces}));
    """)
    first, second = context.new_page(), context.new_page()
    for view, name in ((first, 'one'), (second, 'two')):
        view.goto(url + '#desktop=' + name)
        view.wait_for_function("window.lastMessage?.action === 'ready'")
    first.locator('[data-action=settings]').click()
    first.locator('[data-section=terminal]').click()
    assert first.locator('.suite-page > h2').inner_text() == 'Terminal'
    first.locator('[data-workspace=two]').click()
    second.locator('.settings-workspace').click()
    assert second.evaluate('lastMessage') == {'action': 'select', 'target': 'one'}
    first.evaluate("deliver({data:{detached:[],order:['two','one']}})")
    assert first.locator('.suite-page > h2').inner_text() == 'Themes'
    assert first.locator('.tabs [aria-selected=true]').inner_text() == '⚙ Settings'
    first.keyboard.press('Escape')
    second.locator('.settings-workspace').wait_for(state='detached')
    context.close()


root = Path(__file__).resolve().parent.parent
server = BrowserTestServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page(viewport={'width': 1100, 'height': 900})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1&testReplay=1', wait_until='networkidle')
        def select_section(section):
            item = page.locator(f'nav [data-section={section}]')
            if item.is_hidden():
                group = item.get_attribute('data-parent')
                page.locator(f'nav [data-group="{group}"]').click()
            item.click()

        settings = page.get_by_role('button', name='Settings', exact=True)
        settings.click()
        panel = page.locator('.suite-settings')
        tab = page.locator('.tabs .settings-workspace')
        assert panel.bounding_box() == page.locator('.workspace-stage').bounding_box()
        assert page.locator('.grid').is_hidden()
        settings.click()
        assert panel.is_hidden() and tab.count() == 0
        assert page.locator('.grid').is_visible()
        assert settings.get_attribute('aria-pressed') == 'false'
        settings.click()
        assert tab.count() == 1 and tab.get_attribute('aria-selected') == 'true'
        assert page.locator('.tabs [aria-selected=true]').count() == 1
        assert page.locator('nav [data-section]').all_text_contents()[:2] == ['Themes', 'Appearance']
        assert page.locator('nav [aria-current]').get_attribute('data-section') == 'themes'
        assert page.locator('.font-grid').count() == 0
        scenes = page.locator('.theme-scenes [role=img]')
        assert scenes.count() == 2
        assert scenes.first.bounding_box()['y'] < scenes.last.bounding_box()['y']
        assert scenes.first.bounding_box()['x'] == scenes.last.bounding_box()['x']
        assert page.locator('.theme-options').bounding_box()['x'] < scenes.first.bounding_box()['x']

        options = page.locator('.theme-options')
        assert options.locator('h3').all_text_contents() == ['Color Palettes', 'Themes']
        assert options.evaluate("el => getComputedStyle(el).scrollbarWidth === 'auto'")
        assert options.evaluate("el => getComputedStyle(el, '::-webkit-scrollbar').display !== 'none'")

        def images():
            return [image.screenshot() for image in scenes.all()]

        before = page.evaluate("document.adoptedStyleSheets.length")
        page.locator('.theme-options').get_by_text('Blueprint', exact=True).click()
        blueprint = images()
        page.locator('.theme-options').get_by_text('Lagoon', exact=True).click()
        assert all(old != new for old, new in zip(blueprint, images()))
        assert page.evaluate("document.adoptedStyleSheets.length") > before
        page.locator('.theme-options').get_by_text('Default', exact=True).click()
        select_section('appearance')
        page.locator('[data-mode=light]').click()
        select_section('themes')
        day = images()
        select_section('appearance')
        page.locator('[data-mode=dark]').click()
        select_section('themes')
        assert all(old != new for old, new in zip(day, images()))
        page.set_viewport_size({'width': 390, 'height': 840})
        assert scenes.first.bounding_box()['y'] < scenes.last.bounding_box()['y']
        assert scenes.last.bounding_box()['x'] + scenes.last.bounding_box()['width'] <= 390
        page.set_viewport_size({'width': 1100, 'height': 900})
        assert panel.locator('.apply, .discard').count() == 0
        assert page.locator('.theme-options [aria-pressed=true]').inner_text() == 'Default'
        select_section('appearance')
        assert panel.locator('.apply, .discard').count() == 0
        assert page.locator('.mode-card [data-mode]').count() == 3
        page.get_by_label('TermGrid terminal font size', exact=True).fill('18')
        page.locator('.tabs .tab-label').nth(1).click()
        assert panel.is_hidden() and tab.get_attribute('aria-selected') == 'false'
        settings.click()
        assert panel.is_visible() and tab.count() == 1
        assert page.locator('.suite-page > h2').inner_text() == 'Themes'
        select_section('appearance')
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '18'
        page.locator('[data-section=terminal]').click()
        page.locator('.tabs .tab').nth(0).press('Enter')
        assert panel.is_hidden()
        tab.click()
        assert page.locator('.suite-page > h2').inner_text() == 'Themes'
        page.keyboard.press('Escape')
        assert tab.count() == 0 and page.locator('.grid').is_visible()
        assert settings.evaluate('el => document.activeElement === el')
        settings.click()
        page.get_by_role('button', name='Close settings').click()
        page.get_by_role('button', name='Team A').click()
        settings.click()
        assert page.get_by_text('Open Settings to').count() == 0
        page.locator('nav [data-section=sounds]').click()
        assert panel.locator('#sound-packs').count() == 0
        select_section('terminal')
        assert panel.locator('.settings-tabs').count() == 0
        assert panel.locator('.settings-turn-action').is_visible()
        utilities = page.locator('.settings-utilities button')
        assert utilities.count() == 3
        bounds = [item.bounding_box() for item in utilities.all()]
        assert all(box['width'] == box['height'] == 32 and box['y'] == bounds[0]['y'] for box in bounds)
        assert all(item.get_attribute('data-tooltip') for item in utilities.all())
        select_section('appearance')
        page.locator('.font-controls button').last.click()
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '19'
        page.get_by_label('Terminal font family').select_option('Fira Code')
        assert 'Fira Code' in page.locator('.sample').evaluate('(el) => el.style.fontFamily')
        page.get_by_label('Terminal palette').select_option('light')
        page.locator('[name=cursorStyle]').select_option('bar')
        page.get_by_label('Cursor blink').uncheck()
        page.locator('[data-mode=dark]').click()
        select_section('terminal')
        page.get_by_role('switch', name='Multi-line paste guard').check()
        select_section('hotkeys')
        page.get_by_label('Terminal right-click').select_option('paste')
        assert page.locator('[data-binding=close]').inner_text().find('Ctrl+W') >= 0
        page.get_by_role('button', name='Delete · Close window').click()
        assert 'Unmapped' in page.locator('[data-binding=close]').inner_text()
        page.get_by_role('button', name='Revert to default · Close window').click()
        assert 'Alt+W' in page.locator('[data-binding=close]').inner_text()
        select_section('terminal')
        assert page.get_by_label('Terminal scrollback').is_hidden()
        assert page.get_by_role('button', name='5000 lines of scrollback', exact=True).get_attribute('aria-pressed') == 'true'
        page.get_by_role('button', name='10000 lines of scrollback').click()
        assert page.get_by_label('Terminal scrollback').input_value() == '10000'
        assert page.get_by_label('Terminal scrollback').is_hidden()
        page.get_by_role('button', name='Custom…').click()
        assert page.get_by_label('Terminal scrollback').evaluate('(el) => el === document.activeElement')
        page.get_by_label('Terminal scrollback').fill('12345')
        assert all(v == 'false' for v in page.locator('.settings-presets button').evaluate_all("els => els.map(e => e.getAttribute('aria-pressed'))"))
        page.get_by_role('button', name='visual attention alert').click()
        page.get_by_role('button', name='Steer', exact=True).click()
        assert page.evaluate("JSON.parse(localStorage.getItem('termgrid-mock-settings')).managedTurnAction") == 'steer'
        assert page.get_by_role('switch', name='Save layout on edit').count() == 0
        assert page.get_by_text('All workspaces', exact=True).filter(visible=True).count() == 2
        assert page.get_by_role('button', name='Done', exact=True).is_visible()
        page.get_by_role('switch', name='Confirm before closing').uncheck()
        assert page.get_by_label('Default layout preset').count() == 0
        page.locator('.dialog[open] button[value="confirm"]').click()
        page.wait_for_function("document.documentElement.dataset.theme === 'night'")
        assert 'Night' in page.locator('[data-action="theme"]').get_attribute('data-tooltip')
        page.evaluate('''() => { const original = Terminal.prototype.paste; Terminal.prototype.paste = function(text) { window.__pasted = text; return original.call(this, text); }; }''')
        page.locator('.tile[data-pane="planner"] textarea').evaluate('''el => {
            const data = new DataTransfer(); data.setData('text/plain', 'one\\ntwo');
            el.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: data}));
        }''')
        assert page.get_by_text('Paste multiple lines?').is_visible()
        page.locator('.dialog[open] button[value="cancel"]').click()
        assert not page.evaluate("(window.__termgridReplayReplies || []).includes('one\\rtwo')")
        page.wait_for_timeout(100)
        page.locator('.tile[data-pane="planner"] textarea').evaluate('''el => {
            const data = new DataTransfer(); data.setData('text/plain', 'one\\ntwo');
            el.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: data}));
        }''')
        page.locator('.dialog[open] button[value="confirm"]').click()
        page.wait_for_function("window.__pasted === 'one\\ntwo'", timeout=3000)
        assert 'one\rtwo' in page.evaluate('window.__termgridReplayReplies || []')
        page.evaluate("Object.defineProperty(navigator, 'clipboard', {value: {readText: async () => 'one\\ntwo'}, configurable: true})")
        page.locator('.terminal').first.click(button='right')
        assert page.get_by_text('Paste multiple lines?').is_visible()
        page.locator('.dialog[open] button[value="cancel"]').click()
        settings.click()
        select_section('appearance')
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '19'
        select_section('appearance')
        assert page.get_by_label('Terminal font family').input_value() == 'Fira Code'
        assert page.get_by_label('Terminal palette').input_value() == 'light'
        assert page.locator('[name=cursorStyle]').input_value() == 'bar'
        assert not page.get_by_label('Cursor blink').is_checked()
        assert page.locator('.terminal').first.evaluate('el => getComputedStyle(el).backgroundColor') == 'rgb(255, 255, 255)'
        select_section('terminal')
        assert page.get_by_role('switch', name='Multi-line paste guard').is_checked()
        select_section('hotkeys')
        assert page.get_by_label('Terminal right-click').input_value() == 'paste'
        select_section('terminal')
        assert page.get_by_label('Terminal scrollback').input_value() == '12345'
        assert page.get_by_label('Terminal scrollback').is_visible()
        select_section('terminal')
        assert page.get_by_role('button', name='visual attention alert').get_attribute('aria-pressed') == 'true'
        assert not page.get_by_role('switch', name='Confirm before closing').is_checked()
        select_section('appearance')
        page.get_by_label('TermGrid terminal font size', exact=True).fill('16')
        select_section('terminal')
        select_section('appearance')
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '16'
        page.locator('[data-mode=light]').click()
        page.get_by_role('button', name='Close settings').click()
        page.wait_for_function("document.documentElement.dataset.theme === 'day'")
        settings.click()
        select_section('appearance')
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '16'
        select_section('terminal')
        assert not page.get_by_role('switch', name='Confirm before closing').is_checked()
        page.get_by_role('button', name='Close settings').click()
        page.wait_for_timeout(500)
        page.reload(wait_until='networkidle')
        page.get_by_role('button', name='Settings', exact=True).click()
        select_section('appearance')
        assert page.get_by_label('Terminal font family').input_value() == 'Fira Code'
        assert page.get_by_label('Terminal palette').input_value() == 'light'
        assert page.locator('[name=cursorStyle]').input_value() == 'bar'
        assert not page.get_by_label('Cursor blink').is_checked()
        select_section('terminal')
        assert page.get_by_role('button', name='Steer', exact=True).get_attribute('aria-pressed') == 'true'
        page.get_by_role('button', name='Close settings').click()
        page.get_by_role('button', name='Add workspace').click()
        page.get_by_label('Workspace name').fill('Tiling test')
        page.get_by_label('Workspace name').press('Enter')
        page.get_by_role('button', name='Add Builder').click()
        page.get_by_label('Pane name').fill('tiling-first')
        page.get_by_role('button', name='Create & start').click()
        page.get_by_role('button', name='Tiling test').wait_for()
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.get_by_role('button', name='Add Builder').click()
        page.get_by_label('Pane name').fill('tiling-second')
        page.get_by_role('button', name='Create & start').click()
        page.wait_for_function("document.querySelectorAll('.tile').length === 2")
        page.wait_for_timeout(500)
        layout = page.evaluate("JSON.parse(localStorage.getItem('termgrid-mock-settings')).workspaces.find(w => w.name === 'Tiling test').layout")
        assert sorted((rect['x'], rect['y'], rect['w'], rect['h']) for rect in layout.values()) == [(0, 0, 6, 12), (6, 0, 6, 12)]
        assert not errors, errors
        print('PASS: settings controls, validation, cancel, save and themes')
        check_native_settings(browser, f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
