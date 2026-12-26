"""Opt-in, headless generic shell dialog smoke test with a mock transport."""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

from browser_fixture import serve_browser_files

root = Path(__file__).resolve().parent.parent
with serve_browser_files(root) as base_url:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER'))
        page = browser.new_page(viewport={'width': 1280, 'height': 760})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(f'{base_url}/static/index.html?mock=1&profile=generic', wait_until='networkidle')
        page.get_by_role('button', name='Workspace', exact=True).click()
        page.get_by_role('button', name='Add pane', exact=True).click()
        assert page.get_by_role('button', name='Chatroom', exact=True).evaluate('button => button === document.activeElement')
        first = page.get_by_role('button', name='Add PowerShell', exact=True)
        first.press('Enter')
        shell = page.get_by_label('Shell', exact=True)
        shell.wait_for()
        assert shell.locator('option').all_text_contents() == ['PowerShell', 'cmd']
        assert shell.input_value() == 'powershell'
        assert page.get_by_label('Pane name').input_value() == 'PowerShell'
        page.get_by_label('Pane name').fill('Buildconsole')
        page.get_by_label('Startup command (optional)').fill('Get-Location')
        assert page.get_by_label('Start automatically when TermGrid starts').is_checked()
        if os.environ.get('TERMGRID_TEST_SCREENSHOT'):
            page.screenshot(path=os.environ['TERMGRID_TEST_SCREENSHOT'])
        # Hold the first write so a pending save and a retry exercise the same draft.
        page.evaluate("""async () => {
            const { MockTransport } = await import('/static/mock.js');
            const create = MockTransport.prototype.createLayoutPane;
            MockTransport.prototype.createLayoutPane = function () {
                MockTransport.prototype.createLayoutPane = create;
                return new Promise((resolve, reject) => {
                    window.failSave = () => reject(new Error('Layout write failed'));
                });
            };
        }""")
        submit = page.get_by_role('button', name='Create & start')
        submit.click()
        page.wait_for_function('typeof window.failSave === "function"')
        dialog = page.get_by_role('dialog')
        assert dialog.is_visible() and submit.is_disabled()
        page.keyboard.press('Escape')
        assert dialog.is_visible()
        page.evaluate('window.failSave()')
        page.get_by_text('Layout write failed').wait_for(timeout=3000)
        assert submit.is_enabled()
        assert page.get_by_label('Pane name').input_value() == 'Buildconsole'
        assert page.get_by_label('Startup command (optional)').input_value() == 'Get-Location'
        assert page.locator('.tile').count() == 0
        submit.click()
        page.get_by_text('Buildconsole', exact=True).wait_for()
        assert page.get_by_role('button', name='Configure pane').count() == 0
        assert not errors, errors
        browser.close()
        print('PASS: generic shell creation in mock UI')
