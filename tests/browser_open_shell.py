"""Headless Add-pane shell choice checks using TermGrid's mock transport."""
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
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        page.get_by_role('button', name='Team A', exact=True).click()
        page.get_by_role('button', name='Add pane', exact=True).click()
        assert page.get_by_role('button', name='Create Command Prompt pane').count() == 1
        assert page.get_by_role('button', name='Create PowerShell pane').count() == 0
        assert page.get_by_role('radio', name='Codex').count() == 1
        if os.environ.get('TERMGRID_TEST_SCREENSHOT'):
            page.screenshot(path=os.environ['TERMGRID_TEST_SCREENSHOT'])
        page.get_by_role('button', name='Create Command Prompt pane').click()
        assert page.get_by_label('Shell').input_value() == 'cmd'
        page.get_by_label('Pane name').fill('New cmd')
        page.get_by_role('button', name='Create & start').click()
        page.get_by_text('New cmd', exact=True).wait_for()
        assert page.get_by_role('button', name='cmd', exact=True).count() == 1
        page.evaluate("document.dispatchEvent(new CustomEvent('termgrid:add-pane', {detail: {kind: 'shell', shell: 'cmd'}}))")
        assert page.get_by_label('Shell').input_value() == 'cmd'
        suggested = page.get_by_label('Pane name').input_value()
        assert suggested
        page.get_by_label('Pane name').press('Enter')
        page.locator('.tile-title').get_by_text(suggested, exact=True).wait_for()
        page.evaluate("document.dispatchEvent(new CustomEvent('termgrid:add-pane', {detail: {kind: 'agent', role: 'codex'}}))")
        assert page.get_by_role('radio', name='Codex').get_attribute('aria-checked') == 'true'
        assert not errors, errors
        # A real transport gets a fresh server snapshot each time the picker opens.
        page.close()
        page = browser.new_page(viewport={'width': 1280, 'height': 760})
        state = {'status': 'running'}
        def handle(route):
            if route.request.url.endswith('/api/bootstrap'):
                route.fulfill(json={'sessionToken': 'test', 'profile': 'ai', 'defaultCwd': str(root),
                                    'shells': [{'id': 'cmd', 'label': 'Command Prompt'}],
                                    'panes': [{'id': 'launcher', 'title': 'cmd', 'role': 'launcher', 'shellType': 'cmd', 'status': state['status']}],
                                    'settings': {'workspaces': [{'id': 'one', 'name': 'Workspace', 'layout': {}}]}})
            elif route.request.url.endswith('/api/ws-ticket'):
                route.fulfill(json={'ticket': 'test'})
            else:
                route.fulfill(json={'ok': True})
        page.route('**/api/**', handle)
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html', wait_until='networkidle')
        page.get_by_role('button', name='Workspace', exact=True).click()
        state['status'] = 'stopped'
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.locator('.dialog[open]').wait_for()
        assert page.get_by_role('button', name='Create Command Prompt pane').count() == 0
        page.locator('.dialog button[value=cancel]').click()
        state['status'] = 'running'
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.locator('.dialog[open]').wait_for()
        assert page.get_by_role('button', name='Create Command Prompt pane').count() == 1
        browser.close()
        print('PASS: running shell choice, independent pane and launchpad preselection')
finally:
    server.shutdown()
