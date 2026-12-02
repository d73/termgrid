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
        assert page.get_by_role('button', name='Create cmd pane').count() == 1
        assert page.get_by_role('button', name='Create Other pane').count() == 1
        shell_row = page.locator('.shell-picker')
        assert shell_row.locator('button').all_text_contents() == ['PowerShell', 'cmd', 'Other']
        assert page.get_by_role('button', name='Create PowerShell pane').count() == 1
        assert page.get_by_role('button', name='Create PowerShell pane').evaluate(
            'button => button === document.activeElement')
        assert page.get_by_role('radio', name='Builder').count() == 1
        dialog = page.locator('.add-pane-dialog')
        assert dialog.bounding_box()['width'] == 410
        assert shell_row.evaluate("""row => {
            const chips = [...row.children];
            return chips.every(chip => chip.offsetTop === chips[0].offsetTop &&
                Math.abs(chip.getBoundingClientRect().width - chips[0].getBoundingClientRect().width) < 1) &&
                row.scrollWidth === row.clientWidth &&
                chips[0].getBoundingClientRect().left === row.getBoundingClientRect().left &&
                chips.at(-1).getBoundingClientRect().right === row.getBoundingClientRect().right;
        }""")
        services = page.get_by_role('radiogroup', name='Services')
        columns = "grid => getComputedStyle(grid).gridTemplateColumns.split(' ').length"
        assert services.evaluate(columns) == 4
        dialog.evaluate("dialog => dialog.style.width = '220px'")
        assert shell_row.evaluate("""row => [...row.children].every(chip =>
            chip.offsetTop === row.firstElementChild.offsetTop) && row.scrollWidth > row.clientWidth &&
            row.getBoundingClientRect().right < row.closest('dialog').getBoundingClientRect().right""")
        other = shell_row.get_by_role('button', name='Create Other pane')
        other.focus()
        assert shell_row.evaluate('row => row.scrollLeft > 0')
        assert services.evaluate(columns) == 2
        dialog.evaluate("dialog => dialog.style.removeProperty('width')")
        cmd = shell_row.get_by_role('button', name='Create cmd pane')
        cmd.hover()
        assert dialog.locator('.floating-tooltip').inner_text() == 'Start a new cmd session'
        page.get_by_role('button', name='Create Other pane').click()
        assert page.get_by_label('Working directory').input_value() == r'C:\Projects'
        assert page.get_by_label('Startup command (required)').get_attribute('required') is not None
        page.get_by_label('Name', exact=True).fill('Build')
        page.get_by_role('button', name='Create', exact=True).click()
        assert page.locator('.dialog').evaluate('(el) => el.open')
        page.get_by_label('Startup command (required)').fill('echo hello')
        page.get_by_role('button', name='Create', exact=True).click()
        page.locator('.tile-title').get_by_text('Build', exact=True).wait_for()
        page.locator('.tile', has=page.get_by_text('Build', exact=True)).get_by_label('Configure pane').click()
        assert page.get_by_label('Startup command (required)').input_value() == 'echo hello'
        page.locator('.dialog button[value=cancel]').click()
        page.get_by_role('button', name='Add pane', exact=True).click()
        if os.environ.get('TERMGRID_TEST_SCREENSHOT'):
            page.screenshot(path=os.environ['TERMGRID_TEST_SCREENSHOT'])
        page.get_by_role('button', name='Create cmd pane').click()
        assert page.get_by_label('Shell', exact=True).input_value() == 'cmd'
        assert not page.get_by_label('Run as administrator').is_checked()
        assert page.locator('.admin-warning').is_hidden()
        assert page.get_by_label('Pane name').evaluate('el => document.activeElement === el')
        page.keyboard.press('Escape')
        assert not page.locator('.dialog').evaluate('(el) => el.open')
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.get_by_role('button', name='Create cmd pane').click()
        page.get_by_label('Pane name').fill('New cmd')
        page.get_by_label('Run as administrator').check()
        assert page.locator('.admin-warning').is_visible()
        assert 'Windows may elevate without asking' in page.locator('.admin-warning').inner_text()
        page.get_by_label('Working directory').press('Enter')
        page.get_by_text('New cmd', exact=True).wait_for()
        page.locator('.tile', has=page.locator('.tile-title', has_text='New cmd')).get_by_label('Configure pane').click()
        assert page.get_by_label('Run as administrator').is_checked()
        page.locator('.dialog button[value=cancel]').click()
        page.wait_for_timeout(100)
        assert page.get_by_role('button', name='cmd', exact=True).count() == 0
        page.evaluate("document.dispatchEvent(new CustomEvent('termgrid:add-pane', {detail: 'cmd'}))")
        assert page.get_by_label('Shell', exact=True).input_value() == 'cmd'
        suggested = page.get_by_label('Pane name').input_value()
        assert suggested
        page.get_by_label('Pane name').press('Enter')
        page.locator('.tile-title').get_by_text(suggested, exact=True).wait_for()
        page.evaluate("document.dispatchEvent(new CustomEvent('termgrid:add-pane', {detail: 'builder'}))")
        assert page.get_by_role('radio', name='Builder').get_attribute('aria-checked') == 'true'
        page.locator('.dialog button[value=cancel]').click()
        page.wait_for_timeout(100)
        page.evaluate("async () => { const {MockTransport} = await import('/static/mock.js'); MockTransport.prototype.action = async () => { throw new Error('Administrator permission was declined'); }; }")
        page.evaluate("document.dispatchEvent(new CustomEvent('termgrid:add-pane', {detail: 'cmd'}))")
        page.get_by_label('Pane name').fill('Denied admin')
        page.get_by_label('Run as administrator').check()
        page.get_by_label('Pane name').press('Enter')
        denied = page.locator('.tile', has=page.locator('.tile-title', has_text='Denied admin'))
        denied.wait_for()
        assert denied.locator('.tile-status').get_attribute('data-status') == 'stopped'
        assert denied.locator('.admin-badge').count() == 0
        denied.get_by_role('button', name='Start pane').click()
        assert page.get_by_text('Administrator permission was declined').is_visible()
        assert not errors, errors
        # An available catalog recipe is selectable regardless of a running instance.
        page.close()
        page = browser.new_page(viewport={'width': 1280, 'height': 760})
        state = {'status': 'running'}
        def handle(route):
            if route.request.url.endswith('/api/bootstrap'):
                route.fulfill(json={'sessionToken': 'test', 'profile': 'ai', 'defaultCwd': str(root),
                                    'revision': 'one', 'catalog': [{'id': 'cmd', 'label': 'cmd', 'kind': 'shell', 'configurable': True}],
                                    'panes': [{'id': 'cmd', 'title': 'cmd', 'role': 'shell', 'shellType': 'cmd', 'status': state['status']}],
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
        assert page.get_by_role('button', name='Create cmd pane').count() == 1
        page.locator('.dialog button[value=cancel]').click()
        state['status'] = 'running'
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.locator('.dialog[open]').wait_for()
        assert page.get_by_role('button', name='Create cmd pane').count() == 1
        page.close()
        page = browser.new_page()
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1&profile=generic', wait_until='networkidle')
        page.get_by_role('button', name='Workspace', exact=True).click()
        page.get_by_role('button', name='Add pane', exact=True).click()
        page.get_by_role('button', name='Create Other pane').click()
        page.get_by_label('Startup command (required)').wait_for()
        browser.close()
        print('PASS: catalog shell choice, independent pane and launchpad preselection')
finally:
    server.shutdown()
