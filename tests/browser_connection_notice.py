"""Connection failure stays visible even with no global status dot or open panes."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.browser_fixture import BrowserDiagnostics, route_static_assets, serve_browser_files

root = Path(__file__).resolve().parent.parent
with serve_browser_files(root) as origin, BrowserDiagnostics() as diagnostics:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page()
        diagnostics.watch(page, "connection notice")
        route_static_assets(page, origin, root / "static")
        bootstrap = {'sessionToken': 'test', 'panes': [], 'settings': {
            'theme': 'system', 'fontSize': 14, 'scrollback': 5000,
            'workspaces': [{'id': 'empty', 'name': 'Empty', 'layout': {}}],
        }}
        page.route('**/api/bootstrap', lambda route: route.fulfill(json=bootstrap))
        page.route('**/api/settings', lambda route: route.fulfill(json={'ok': True}))
        page.route('**/api/heartbeat', lambda route: route.fulfill(json={'ok': True}))
        page.route('**/api/ws-ticket', lambda route: route.fulfill(status=503, json={'detail': 'unavailable'}))
        page.goto(f'{origin}/static/index.html', wait_until='networkidle')
        assert page.locator('.health').count() == 0
        assert page.locator('.brand').count() == 0
        notice = page.locator('.notice')
        page.get_by_text('Connection to termgrid was lost.', exact=False).wait_for(timeout=12000)
        assert notice.is_visible() and 'E_CONNECTION' in notice.inner_text()
        page.wait_for_timeout(5500)
        assert notice.is_visible(), 'connection error must remain visible until dismissed'
        page.get_by_role('button', name='Dismiss message').click()
        assert notice.is_hidden()
        print('PASS: connection failure is persistent and dismissible without a global dot')
        # Both windows must discard their old views when the same port serves a new team.
        context = browser.new_context()
        pages = [context.new_page(), context.new_page()]
        def heartbeat(route):
            token = route.request.headers.get("x-termgrid-token")
            route.fulfill(status=200 if token == bootstrap["sessionToken"] else 403, json={})

        for index, window in enumerate(pages):
            diagnostics.watch(window, f"reload window {index + 1}")
            route_static_assets(window, origin, root / "static")
            window.route('**/api/bootstrap', lambda route: route.fulfill(json=bootstrap))
            window.route('**/api/heartbeat', heartbeat)
            window.route('**/api/ws-ticket', lambda route: route.fulfill(status=503, json={}))
            window.route('**/api/settings', lambda route: route.fulfill(json={'ok': True}))
            window.route('**/api/teams', lambda route: route.fulfill(json={
                "directory": {"version": 1, "teams": {}, "agents": {}}, "revision": "new",
                "efforts": {"codex": [], "claude": [], "agy": []},
            }))
            window.route('**/api/teams/providers', lambda route: route.fulfill(json={}))
            window.goto(page.url, wait_until='networkidle')
            window.get_by_role('button', name='Build a team', exact=True).click(timeout=5000)
            window.get_by_label('Name 1', exact=True).fill(f"Draft{pages.index(window)}", timeout=5000)
        bootstrap.update(sessionToken="second", managedTeam="Second")
        for window in pages:
            window.wait_for_function("performance.getEntriesByType('navigation')[0].type === 'reload'",
                                     timeout=12000)
            window.wait_for_load_state("networkidle")
            field = window.get_by_label('Name 1', exact=True)
            field.wait_for(timeout=5000)
            assert field.input_value() == f"Draft{pages.index(window)}"
        print("PASS: both windows reloaded with their own unsaved changes")
        browser.close()
