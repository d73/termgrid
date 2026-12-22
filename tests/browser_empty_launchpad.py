"""Exercise the empty-tab launchpad against the mock transport."""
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
        page.locator('[data-pane="planner"] .tile-title').dblclick()
        page.get_by_label('Nickname', exact=True).fill('Build')
        page.keyboard.press('Enter')
        page.get_by_text('Build (@Planner)', exact=True).wait_for()
        page.locator('[data-pane="writer"] .tile-head').press('F2')
        page.get_by_label('Nickname', exact=True).fill('Build')
        page.keyboard.press('Enter')
        page.get_by_text('Build (@Writer)', exact=True).wait_for()
        page.reload()
        for name in ('Planner', 'Writer'):
            page.get_by_text(f'Build (@{name})', exact=True).wait_for()
        page.route('http://127.0.0.1:52041/**', lambda route: route.fulfill(body='Chat fixture'))
        page.locator('[data-action="add-workspace"]').click()
        page.get_by_role('button', name='Chatroom + AI').click()
        page.get_by_placeholder('Last room or enter #channel').fill('#dtu')
        assert page.get_by_label('Workspace name').input_value() == 'dtu + Codex'
        page.get_by_role('button', name='Create workspace').click()
        frame = page.locator('.side-chat')
        frame.wait_for()
        assert frame.get_attribute('src') == 'http://127.0.0.1:52041/?room=dtu'
        assert abs(frame.bounding_box()['width'] - 440) < 2
        divider = page.locator('.side-divider')
        divider.press('ArrowRight')
        assert divider.get_attribute('aria-valuenow') == '42'
        page.locator('[data-action="add-workspace"]').click()
        page.locator('.dialog button[value="cancel"]').click()
        assert frame.is_visible()
        page.locator('[data-action="add-workspace"]').click()
        page.get_by_label('Workspace name').fill('New team')
        page.get_by_label('Workspace name').press('Enter')
        page.get_by_role('button', name='Add Builder').click()
        page.get_by_role('textbox', name='Pane name').fill('Temporarypane')
        page.get_by_role('button', name='Create & start').click()
        page.locator('.tile').filter(has=page.get_by_text('Temporarypane', exact=True)).get_by_role('button', name='Close pane').click()
        page.locator('.dialog button[value="confirm"]').click()
        page.get_by_role('heading', name='Add a pane to "New team"').wait_for()
        cancel = page.locator('.empty-cancel')
        assert cancel.is_visible()
        cancel.click()
        assert page.get_by_role('button', name='New team').count() == 0
        assert page.get_by_text('Closed tab “New team”').is_visible()
        page.get_by_role('button', name='Undo').click()
        page.get_by_role('button', name='New team').click()
        assert page.locator('.empty-cancel').is_visible()
        for theme in ('day', 'night'):
            page.locator('html').evaluate('(el, theme) => el.dataset.theme = theme', theme)
            assert page.locator('.empty-choices').get_by_role('button', name='Choose a pane').is_visible()
        page.locator('.empty-choices button').click()
        page.get_by_role('button', name='Add Builder').click()
        assert page.get_by_role('radio', name='Builder').get_attribute('aria-checked') == 'true'
        page.locator('.dialog button[value="cancel"]').click()
        assert page.get_by_role('heading', name='Add a pane to "New team"').is_visible()
        # Drag a pane to the empty tab, then close that tab to make its pane unassigned.
        page.get_by_role('button', name='Team A').click()
        source = page.locator('[data-pane="planner"] .tile-head').bounding_box()
        page.mouse.move(source['x'] + 50, source['y'] + 15)
        page.mouse.down()
        page.mouse.move(source['x'] + 60, source['y'] + 15, steps=2)
        tab = page.get_by_role('button', name='New team').bounding_box()
        page.mouse.move(tab['x'] + tab['width'] / 2, tab['y'] + tab['height'] / 2, steps=8)
        assert page.locator('.tab.drop-target').count() == 1, 'Dragging did not target the new tab'
        page.mouse.up()
        page.get_by_role('button', name='New team').click()
        page.locator('[data-pane="planner"]').wait_for()
        page.locator('.tab[aria-selected="true"]').focus()
        page.keyboard.press('Enter')
        page.get_by_label('Close tab', exact=True).click()
        page.locator('.dialog button[value="confirm"]').click()
        page.locator('[data-action="add-workspace"]').click()
        page.get_by_label('Workspace name').fill('Reopen')
        page.get_by_label('Workspace name').press('Enter')
        assert page.locator('.empty-reopen').count() == 0
        page.get_by_role('button', name='Add Builder').click()
        assert page.locator('.agent-reopen').count() == 0
        page.locator('.dialog button[value="cancel"]').click()
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1&profile=generic', wait_until='networkidle')
        page.get_by_role('button', name='Workspace', exact=True).click()
        assert page.locator('.empty-cancel').count() == 0
        page.locator('.empty-choices button').click()
        page.get_by_role('button', name='Add PowerShell', exact=True).click()
        assert page.get_by_label('Shell', exact=True).input_value() == 'powershell'
        assert page.locator('.agent-reopen').count() == 0
        page.locator('.dialog button[value="cancel"]').click()
        page.locator('[data-action="add-workspace"]').click()
        workspace = page.get_by_label('Workspace name')
        workspace.fill('New terminal')
        workspace.press('Enter')
        first_shell = page.get_by_role('button', name='Add PowerShell', exact=True)
        assert page.get_by_role('button', name='Chatroom', exact=True).evaluate('button => button === document.activeElement')
        first_shell.press('Enter')
        assert page.get_by_label('Shell', exact=True).input_value() == 'powershell'
        assert not errors, errors
        browser.close()
        print('PASS: launchpad selection, cancel, themes, drag-in and no reopen controls')
finally:
    server.shutdown(); server.server_close(); thread.join()
