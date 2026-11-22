"""Connection failure stays visible even with no global status dot or open panes."""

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
        page = browser.new_page()
        bootstrap = {'sessionToken': 'test', 'panes': [], 'settings': {
            'theme': 'system', 'fontSize': 14, 'scrollback': 5000,
            'workspaces': [{'id': 'empty', 'name': 'Empty', 'layout': {}}],
        }}
        page.route('**/api/bootstrap', lambda route: route.fulfill(json=bootstrap))
        page.route('**/api/settings', lambda route: route.fulfill(json={'ok': True}))
        page.route('**/api/heartbeat', lambda route: route.fulfill(json={'ok': True}))
        page.route('**/api/ws-ticket', lambda route: route.fulfill(status=503, json={'detail': 'unavailable'}))
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html', wait_until='networkidle')
        assert page.locator('.health').count() == 0
        assert page.locator('.brand').count() == 0
        notice = page.locator('.notice')
        page.get_by_text('Connection to termgrid was lost.', exact=False).wait_for(timeout=12000)
        assert notice.is_visible() and 'E_CONNECTION' in notice.inner_text()
        page.wait_for_timeout(5500)
        assert notice.is_visible(), 'connection error must remain visible until dismissed'
        page.get_by_role('button', name='Dismiss notice').click()
        assert notice.is_hidden()
        print('PASS: connection failure is persistent and dismissible without a global dot')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
