"""Headless settings utilities and import validation checks."""
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


server = BrowserTestServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        page.get_by_role('button', name='Settings', exact=True).click()
        page.locator('nav [data-section=advanced]').click()
        if os.environ.get('TERMGRID_TEST_SCREENSHOT'):
            page.locator('.dialog[open]').screenshot(path=os.environ['TERMGRID_TEST_SCREENSHOT'])
        assert page.get_by_role('tab', name='Shortcuts').count() == 0
        with page.expect_download() as download_info:
            page.get_by_role('button', name='Export settings').click()
        exported = json.loads(Path(download_info.value.path()).read_text(encoding='utf-8'))
        assert exported['version'] == 1 and 'workspaces' not in exported['preferences']
        assert 'saveLayoutOnEdit' not in exported['preferences']
        page.locator('.settings-dialog input[type=file]').set_input_files({'name': 'bad.json', 'mimeType': 'application/json', 'buffer': b'{"version":1,"preferences":{"workspaces":[]}}'})
        assert page.get_by_text('Settings file contains an unknown or invalid value.').is_visible()
        page.locator('.settings-dialog input[type=file]').set_input_files({'name': 'good.json', 'mimeType': 'application/json', 'buffer': b'{"version":1,"preferences":{"fontSize":20,"terminalPalette":"light"}}'})
        page.wait_for_timeout(500)
        page.get_by_role('button', name='Settings', exact=True).click()
        page.locator('nav [data-section=appearance]').click()
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '20'
        assert page.get_by_label('Terminal palette').input_value() == 'light'
        page.locator('nav [data-section=advanced]').click()
        page.get_by_role('button', name='Reset to defaults').click()
        page.get_by_role('button', name='Cancel', exact=True).first.click()
        page.locator('nav [data-section=appearance]').click()
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '20'
        page.locator('nav [data-section=advanced]').click()
        page.get_by_role('button', name='Reset to defaults').click()
        page.get_by_role('button', name='Reset', exact=True).click()
        page.wait_for_timeout(500)
        page.reload(wait_until='networkidle')
        page.get_by_role('button', name='Settings', exact=True).click()
        page.locator('nav [data-section=appearance]').click()
        assert page.get_by_label('TermGrid terminal font size', exact=True).input_value() == '14'
        assert page.get_by_label('Terminal palette').input_value() == 'dark-slate'
        assert page.locator('.tabs').get_by_role('button', name='Team A').count() == 1
        assert not errors, errors
        browser.close()
        print('PASS: advanced settings, export, validated import and reset')
finally:
    server.shutdown(); server.server_close()
