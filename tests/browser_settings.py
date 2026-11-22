"""Headless coverage for the Settings dialog, using mock transport only."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page(viewport={'width': 1100, 'height': 900})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        settings = page.get_by_role('button', name='Settings', exact=True)
        settings.click()
        assert page.locator('.settings-workspace').count() == 0
        page.get_by_role('button', name='Close settings').click()
        page.get_by_role('button', name='Team A').click()
        settings.click()
        assert page.get_by_role('button', name='System theme').get_attribute('aria-pressed') == 'true'
        page.get_by_role('button', name='Increase font size').click()
        assert page.get_by_label('Terminal font size').input_value() == '15'
        assert '15px preview' in page.locator('.settings-preview').inner_text()
        assert page.get_by_label('Terminal scrollback').is_hidden()
        assert page.get_by_role('button', name='5000 lines of scrollback', exact=True).get_attribute('aria-pressed') == 'true'
        page.get_by_role('button', name='10000 lines of scrollback').click()
        assert page.get_by_label('Terminal scrollback').input_value() == '10000'
        assert page.get_by_label('Terminal scrollback').is_hidden()
        page.get_by_role('button', name='Custom…').click()
        assert page.get_by_label('Terminal scrollback').evaluate('(el) => el === document.activeElement')
        page.get_by_label('Terminal scrollback').fill('12345')
        assert all(v == 'false' for v in page.locator('.settings-presets button').evaluate_all("els => els.map(e => e.getAttribute('aria-pressed'))"))
        page.get_by_role('button', name='Night theme').focus()
        page.keyboard.press('Space')
        assert page.get_by_role('button', name='Night theme').get_attribute('aria-pressed') == 'true'
        page.get_by_role('switch', name='Confirm before closing').uncheck()
        page.locator('.dialog button[value="confirm"]').click()
        page.wait_for_function("document.documentElement.dataset.theme === 'night'")
        assert 'Night' in page.locator('[data-action="theme"]').get_attribute('data-tooltip')
        settings.click()
        assert page.get_by_label('Terminal font size').input_value() == '15'
        assert page.get_by_label('Terminal scrollback').input_value() == '12345'
        assert page.get_by_label('Terminal scrollback').is_visible()
        assert not page.get_by_role('switch', name='Confirm before closing').is_checked()
        if os.environ.get('TERMGRID_SETTINGS_SCREENSHOTS'):
            page.locator('.dialog').screenshot(path=str(root / 'settings-night.png'))
        page.get_by_role('button', name='Day theme').click()
        page.get_by_label('Terminal font size').fill('9')
        page.locator('.dialog button[value="confirm"]').click()
        assert page.locator('.dialog').is_visible()
        page.get_by_label('Terminal font size').fill('16')
        page.locator('.dialog button[value="cancel"]').click()
        page.wait_for_function("document.documentElement.dataset.theme === 'night'")
        settings.click()
        assert page.get_by_label('Terminal font size').input_value() == '15'
        page.get_by_role('button', name='Day theme').click()
        page.locator('.dialog button[value="confirm"]').click()
        settings.click()
        if os.environ.get('TERMGRID_SETTINGS_SCREENSHOTS'):
            page.locator('.dialog').screenshot(path=str(root / 'settings-day.png'))
        assert page.get_by_label('Terminal font size').input_value() == '15'
        assert not page.get_by_role('switch', name='Confirm before closing').is_checked()
        assert not errors, errors
        print('PASS: settings controls, validation, cancel, save and themes')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
