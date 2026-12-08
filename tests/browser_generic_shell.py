"""Opt-in, headless generic shell dialog smoke test with a mock transport."""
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
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER'))
        page = browser.new_page(viewport={'width': 1280, 'height': 760})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1&profile=generic', wait_until='networkidle')
        page.get_by_role('button', name='Workspace', exact=True).click()
        page.get_by_role('button', name='Add pane', exact=True).click()
        first = page.get_by_role('button', name='Create PowerShell pane')
        assert first.evaluate('button => button === document.activeElement')
        first.press('Enter')
        shell = page.get_by_label('Shell', exact=True)
        shell.wait_for()
        assert shell.locator('option').all_text_contents() == ['PowerShell', 'cmd']
        assert shell.input_value() == 'powershell'
        assert page.get_by_label('Pane name').input_value() == 'PowerShell'
        page.get_by_label('Pane name').fill('Build console')
        page.get_by_label('Startup command (optional)').fill('Get-Location')
        assert page.get_by_label('Start automatically when TermGrid starts').is_checked()
        if os.environ.get('TERMGRID_TEST_SCREENSHOT'):
            page.screenshot(path=os.environ['TERMGRID_TEST_SCREENSHOT'])
        page.get_by_role('button', name='Create & start').click()
        page.get_by_text('Build console', exact=True).wait_for()
        page.get_by_role('button', name='Configure pane').click()
        assert page.get_by_label('Pane name').input_value() == 'Build console'
        assert shell.input_value() == 'powershell'
        page.get_by_label('Pane name').fill('Renamed console')
        page.get_by_role('button', name='Apply', exact=True).click()
        page.get_by_text('Renamed console', exact=True).wait_for()
        assert not errors, errors
        browser.close()
        print('PASS: generic shell creation in mock UI')
finally:
    server.shutdown()
