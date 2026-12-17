"""Headless selection copying and persisted setting checks in the mock app."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None, args=['--disable-gpu'])
        page = browser.new_page(viewport={'width': 1100, 'height': 900})
        errors=[]
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.add_init_script("Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => { window.copied = text; }}, configurable: true})")
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        page.get_by_role('button', name='Settings', exact=True).click()
        page.get_by_role('tab', name='Terminal').click()
        switch=page.get_by_role('switch', name='Copy on selection')
        assert not switch.is_checked()
        switch.check()
        page.get_by_label('Right-click').select_option('paste')
        page.get_by_role('button', name='Apply', exact=True).click()
        page.wait_for_timeout(500)
        page.reload(wait_until='networkidle')
        page.get_by_role('button', name='Settings', exact=True).click()
        page.get_by_role('tab', name='Terminal').click()
        assert page.get_by_role('switch', name='Copy on selection').is_checked()
        page.get_by_role('button', name='Close settings').click()
        screen = page.locator('.tile[data-pane="planner"] .xterm-screen')
        box = screen.bounding_box()
        page.mouse.move(box['x'] + 3, box['y'] + 8)
        page.mouse.down()
        page.mouse.move(box['x'] + 55, box['y'] + 8, steps=5)
        page.mouse.up()
        page.wait_for_timeout(100)
        selected = page.evaluate('window.copied')
        assert selected
        page.evaluate("window.copied = ''")
        screen.click(button='right')
        assert page.evaluate('window.copied') == selected
        page.evaluate('''async () => {
          const {installSelectionCopy} = await import('/static/selection-copy.js');
          const el = document.createElement('div'); el.id = 'test-terminal'; document.body.append(el);
          window.testTerm = new Terminal(); testTerm.open(el); testTerm.write('selection test');
          installSelectionCopy(testTerm, el, () => true, () => {});
        }''')
        page.wait_for_timeout(100)
        result = page.evaluate('''() => {
          const received = []; testTerm.onData(data => received.push(data));
          const key = new KeyboardEvent('keydown', {key: 'v', code: 'KeyV', keyCode: 86, ctrlKey: true, bubbles: true, cancelable: true});
          testTerm.textarea.dispatchEvent(key);
          const data = new DataTransfer(); data.setData('text/plain', 'pasted text');
          testTerm.textarea.dispatchEvent(new ClipboardEvent('paste', {clipboardData: data, bubbles: true, cancelable: true}));
          return {prevented: key.defaultPrevented, received};
        }''')
        assert result == {'prevented': False, 'received': ['pasted text']}, result
        page.evaluate("testTerm.select(0, 0, 9)")
        page.locator('#test-terminal .xterm-helper-textarea').focus()
        page.keyboard.press('Control+c')
        assert page.evaluate('window.copied') == 'selection'
        page.evaluate("window.copied = ''; testTerm.select(0, 0, 9)")
        page.locator('#test-terminal .xterm-screen').click(button='right')
        assert page.evaluate('window.copied') == 'selection'
        page.evaluate("window.copied = ''; testTerm.clearSelection()")
        box = page.locator('#test-terminal .xterm-screen').bounding_box()
        page.mouse.move(box['x'] + 3, box['y'] + 8)
        page.mouse.down()
        page.mouse.move(box['x'] + 70, box['y'] + 8, steps=5)
        page.mouse.up()
        page.wait_for_timeout(100)
        assert page.evaluate('window.copied') == page.evaluate('testTerm.getSelection()') != ''
        assert not errors, errors
        print('PASS: setting persistence, Ctrl+C and right-click copy actual xterm selection')
        browser.close()
finally:
    server.shutdown(); server.server_close()
