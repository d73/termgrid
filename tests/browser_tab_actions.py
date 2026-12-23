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
        context = browser.new_context(viewport={'width': 1100, 'height': 900})
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        url = f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1'
        page.goto(url, wait_until='networkidle')
        # Remove Playwright's initial about:blank entry to model a standalone app window.
        context.new_cdp_session(page).send('Page.resetNavigationHistory')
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
        page.locator('[data-action=settings]').click()
        page.locator('nav [data-section=advanced]').click()
        page.get_by_label('Restore workspace', exact=True).select_option(label='Renamed')
        page.locator('.restore-workspace button').click()
        assert page.locator('.tab[aria-selected=true] .tab-label').inner_text() == 'Renamed'
        assert page.locator('.grid .tile:visible').count() == 4
        page.evaluate("localStorage.removeItem('termgrid-mock-settings')")
        page.reload(wait_until='networkidle')  # Restore the mock workspaces for the remaining checks.
        page.locator('.tab-label').nth(1).click()
        assert page.get_by_label('Close tab', exact=True).count() == 0
        page.locator('.tab-label').nth(1).click()
        page.get_by_label('Close tab', exact=True).click()
        # Team B has panes too; cancel, then create an empty workspace.
        page.locator('.dialog button[value="cancel"]').click()
        page.locator('[data-action="add-workspace"]').click()
        page.get_by_label('Workspace name').fill('Empty')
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
        page.evaluate('''() => {
          const settings = JSON.parse(localStorage.getItem('termgrid-mock-settings'));
          settings.workspaces = ['First', 'Second'].map(id => ({
            id, name: id, type: 'web', layout: {}, url: 'https://example.org/' + id
          }));
          settings.activeWorkspaceId = 'First';
          localStorage.setItem('termgrid-mock-settings', JSON.stringify(settings));
        }''')
        page.route('https://example.org/**', lambda route: route.fulfill(body='Test page'))
        page.reload(wait_until='networkidle')
        first = page.locator('iframe[title="First"]')
        first.wait_for()
        page.get_by_text('Second', exact=True).click()
        assert first.count() == 1 and first.is_hidden()
        page.get_by_text('First', exact=True).click()
        page.get_by_text('First', exact=True).click()
        page.get_by_label('Close tab', exact=True).click()
        page.keyboard.press('Escape')
        assert first.is_visible()
        page.get_by_text('First', exact=True).click()
        page.get_by_label('Close tab', exact=True).click()
        assert page.locator('.dialog button[value="cancel"]').evaluate('el => el === document.activeElement')
        page.keyboard.press('Enter')
        page.locator('.dialog').wait_for(state='hidden')
        assert first.is_visible()
        page.get_by_text('First', exact=True).click()
        page.get_by_label('Close tab', exact=True).click()
        page.locator('.dialog button[value="confirm"]').press('Enter')
        first.wait_for(state='detached')
        assert page.locator('.tab-label').all_inner_texts() == ['Second']
        assert page.locator('iframe[title="Second"]').is_visible()
        page.get_by_text('Second', exact=True).click()
        page.wait_for_function('''() => {
          const saved = JSON.parse(localStorage.getItem('termgrid-mock-settings'));
          return saved.workspaces.length === 1 && saved.activeWorkspaceId === 'Second';
        }''')
        assert not errors, errors
        with page.expect_event('close', timeout=5000):
            page.get_by_label('Close TermGrid', exact=True).click()

        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://example.org/**', lambda route: route.fulfill(body='Test page'))
        page.goto(url, wait_until='networkidle')
        # Remove Playwright's initial about:blank entry to model a standalone app window.
        context.new_cdp_session(page).send('Page.resetNavigationHistory')
        assert page.locator('.tab-label').all_inner_texts() == ['Second']
        page.evaluate('''() => {
          const settings = JSON.parse(localStorage.getItem('termgrid-mock-settings'));
          settings.workspaces = [{id: 'Terminal', name: 'Terminal', layout: {}}];
          settings.activeWorkspaceId = 'Terminal';
          localStorage.setItem('termgrid-mock-settings', JSON.stringify(settings));
        }''')
        page.reload(wait_until='networkidle')
        page.locator('.tab-label').get_by_text('Terminal', exact=True).click()
        page.evaluate("history.pushState({}, '', '#extra')")
        page.get_by_label('Close TermGrid', exact=True).click()
        page.get_by_text('Use Alt+F4 to close the TermGrid window.').wait_for(timeout=3000)
        context.new_cdp_session(page).send('Page.resetNavigationHistory')
        page.locator('.tab-label').get_by_text('Terminal', exact=True).click()
        with page.expect_event('close', timeout=5000):
            page.get_by_label('Close TermGrid', exact=True).click()
        page = browser.new_page()
        page.set_default_timeout(3000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.add_init_script('''window.chrome ??= {}; window.chrome.webview = {
            addEventListener(_, handler) { this.handler = handler },
            postMessage(msg) {
                window.lastMessage = msg
                if (msg.action === 'ready') {
                    window.widths = () => [...document.querySelectorAll('.xterm-screen')].map(el => el.offsetWidth)
                    window.initialWidths = widths()
                    this.handler({data:{order:msg.ids, detached:[]}})
                }
            }
        }''')
        page.goto(url + '#desktop=', wait_until='networkidle')

        assert page.evaluate('initialWidths.length && initialWidths.every((w,i) => w > 0 && w === widths()[i])')
        # Simulate a window resize while this desktop workspace is hidden.
        page.evaluate("Object.defineProperty(document, 'hidden', {value:true, configurable:true})")
        page.set_viewport_size({'width': 980, 'height': 800})
        resumed = page.evaluate('''() => {
            delete document.hidden
            document.dispatchEvent(new Event('visibilitychange'))
            return widths()
        }''')
        assert resumed != page.evaluate('initialWidths')
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))")
        assert resumed == page.evaluate('widths()')
        active = page.locator('.tab[data-workspace][aria-selected=true]')
        active.click()
        assert active.get_by_label('Close tab', exact=True).is_visible()
        active.get_by_label('Rename tab (F2)').click()
        page.get_by_label('Tab name', exact=True).fill('Renamed')
        page.keyboard.press('Enter')
        assert 'Renamed' in active.inner_text()
        active.click()
        active.get_by_label('Close tab', exact=True).click()
        page.locator('.dialog').get_by_role('button', name='Close tab', exact=True).click()
        page.wait_for_function("lastMessage.action === 'closeEmpty'")
        page.locator('.tab[data-workspace][aria-selected=false]').first.click()
        assert page.evaluate('lastMessage.action') == 'select'
        assert not errors, errors
        browser.close()
        print('PASS: tab actions, rename, confirmation, undo, and themes')
finally:
    server.shutdown(); server.server_close(); thread.join()

