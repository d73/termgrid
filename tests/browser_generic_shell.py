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
        page.get_by_role('button', name='Create & start').click()
        page.get_by_text('Buildconsole', exact=True).wait_for()
        assert page.get_by_role('button', name='Configure pane').count() == 0
        assert not errors, errors
        browser.close()
        print('PASS: generic shell creation in mock UI')
