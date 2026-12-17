"""Exercise tab actions without attaching to live terminals."""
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
        page.locator('.tab[data-workspace-index="1"] .tab-label').click()
        tab = page.locator('.tab[data-workspace-index="0"]')
        assert page.get_by_label('Close tab', exact=True).count() == 0
        tab.locator('.tab-label').hover()
        assert page.get_by_label('Close tab', exact=True).count() == 0
        tab.locator('.tab-label').click()
        assert page.get_by_label('Close tab', exact=True).count() == 0
        tab.locator('.tab-label').click()
        page.get_by_label('Rename tab (F2)').click()
        assert page.locator('.tab-rename + button').get_attribute('aria-label') == 'Cancel rename'
        assert page.locator('.tab-rename + button + button').get_attribute('aria-label') == 'Save tab name'
        if os.environ.get('TERMGRID_TAB_SCREENSHOTS'):
            page.screenshot(path=str(root / 'tab-rename-day.png'))
        page.get_by_label('Tab name', exact=True).fill('  Renamed  ')
        page.get_by_label('Tab name', exact=True).press('Enter')
        assert page.locator('.tab-label').first.inner_text() == 'Renamed'
        tab.focus(); page.keyboard.press('F2')
        page.get_by_label('Tab name', exact=True).fill('discarded')
        page.keyboard.press('Escape')
        assert page.locator('.tab-label').first.inner_text() == 'Renamed'
        tab.locator('.tab-label').dblclick()
        assert page.get_by_label('Close tab', exact=True).is_visible()
        assert page.get_by_label('Tab name', exact=True).count() == 0
        page.keyboard.press('Escape')
        tab.locator('.tab-label').click()
        page.get_by_label('Close tab', exact=True).click()
        assert 'its panes will no longer appear in a tab' in page.locator('.dialog-body').inner_text().lower()
        assert page.locator('.dialog-actions [value="cancel"]').evaluate('(el) => document.activeElement === el')
        assert page.locator('.dialog-actions [value="confirm"]').inner_text() == 'Close tab'
        assert 'destructive-action' in page.locator('.dialog-actions [value="confirm"]').get_attribute('class')
        page.keyboard.press('Escape')
        assert not page.locator('.dialog').is_visible()
        assert page.locator('.tab-label').first.inner_text() == 'Renamed'
        tab.locator('.tab-label').click()
        page.get_by_label('Close tab', exact=True).click()
        page.keyboard.press('Enter')
        page.get_by_text('Renamed', exact=True).wait_for(state='detached')
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.reload(wait_until='networkidle')  # Restore the mock workspaces for the remaining checks.
        page.locator('.tab-label').nth(1).click()
        assert page.get_by_label('Close tab', exact=True).count() == 0
        page.locator('.tab-label').nth(1).click()
        page.get_by_label('Close tab', exact=True).click()
        # Team B has panes too; cancel, then create an empty workspace.
        page.locator('.dialog button[value="cancel"]').click()
        page.locator('[data-action="add-workspace"]').click()
        page.locator('.dialog-body input').fill('Empty')
        assert page.get_by_role('button', name='Add Builder').is_visible()
        if os.environ.get('TERMGRID_TAB_SCREENSHOTS'):
            page.screenshot(path=str(root / 'workspace-order-day.png'))
        page.get_by_role('button', name='Add Builder').click()
        page.locator('.dialog button[value="confirm"]').click()
        page.locator('.tab-label').get_by_text('Empty', exact=True).wait_for(state='visible')
        page.locator('.tab-label').get_by_text('Empty', exact=True).click()
        page.get_by_label('Close tab', exact=True).click()
        page.locator('.dialog button[value="confirm"]').click()
        page.locator('.tab-label').get_by_text('Empty', exact=True).wait_for(state='detached')
        for theme in ('day', 'night'):
            page.locator('html').evaluate('(el, theme) => el.dataset.theme = theme', theme)
            page.locator('.tab-label').get_by_text('Team B', exact=True).click()
            if os.environ.get('TERMGRID_TAB_SCREENSHOTS'):
                page.screenshot(path=str(root / f'tab-actions-{theme}.png'))
            page.locator('.grid').click(position={'x': 3, 'y': 3}, force=True)
            assert page.get_by_label('Close tab', exact=True).count() == 0
        assert not errors, errors
        browser.close()
        print('PASS: tab actions, rename, confirmation, undo, and themes')
finally:
    server.shutdown(); server.server_close(); thread.join()

