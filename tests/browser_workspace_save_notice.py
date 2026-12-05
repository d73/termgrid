"""Verify workspace navigation with autosave disabled and after a save conflict."""

import os
import re
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from browser_layout_revision import QuietHandler


def check_switching(browser, url, autosave):
    page = browser.new_page()
    writes = []
    settings = {
        'saveLayoutOnEdit': autosave,
        'confirmExit': False,
        'activeWorkspaceId': 'tools',
        'workspaces': [
            {'id': 'tools', 'name': 'Tools', 'layout': {'shell': {'x': 0, 'y': 0, 'w': 12, 'h': 12}}},
            {'id': 'notes', 'name': 'Notes', 'layout': {}},
        ],
    }
    message = 'The layout or catalog was edited on disk. Restart TermGrid to load the changes.'

    def handle_api(route):
        path = route.request.url.rsplit('/api/', 1)[-1]
        if path == 'bootstrap':
            route.fulfill(json={
                'sessionToken': 'test', 'settings': settings, 'revision': '1', 'catalog': [],
                'panes': [{'id': 'shell', 'title': 'Shell', 'status': 'running'}],
            })
        elif path == 'settings':
            writes.append(route.request.post_data_json)
            route.fulfill(status=409, json={'detail': {'code': 'layout_conflict', 'message': message}})
        else:
            route.fulfill(json={'ticket': 'test'})

    page.route('**/api/**', handle_api)
    page.route_web_socket(re.compile(r'/ws/'), lambda _: None)
    page.goto(url)
    tools = page.get_by_role('button', name='Tools', exact=True)
    notes = page.get_by_role('button', name='Notes', exact=True)
    notice = page.get_by_role('status')
    dismiss = page.get_by_role('button', name='Dismiss notice')
    shell = page.locator('[data-pane="shell"] .xterm')
    expect(shell).to_be_visible()
    shell.evaluate('(element) => { element.dataset.continuity = "original"; }')

    def rename_to_fail():
        page.locator('.tab[aria-selected="true"]').press('F2')
        field = page.get_by_role('textbox', name='Tab name')
        field.fill('Rejected')
        field.press('Enter')
        expect(notice).to_contain_text(message)
        expect(notice).to_contain_text('(E_SETTINGS_SAVE)')

    if autosave:
        rename_to_fail()
        shell.locator('textarea').press('Escape')
        expect(notice).to_be_visible()
        dismiss.focus()
        expect(dismiss).to_have_css('outline-width', '2px')
        dismiss.press('Enter')
        expect(notice).to_be_hidden()
        expect(tools).to_be_focused()

    notes.click()
    expect(notes).to_have_attribute('aria-selected', 'true')
    expect(shell).to_have_count(0)
    tools.click()
    expect(tools).to_have_attribute('aria-selected', 'true')
    expect(shell).to_have_attribute('data-continuity', 'original')
    expect(page.get_by_role('img', name='running')).to_be_visible()
    expect(notice).to_be_hidden()
    assert len(writes) == int(autosave), writes

    if autosave:
        rename_to_fail()
        dismiss.press('Space')
        expect(notice).to_be_hidden()
        expect(tools).to_be_focused()
        rename_to_fail()
        dismiss.press('Escape')
        expect(notice).to_be_hidden()
        expect(tools).to_be_focused()
        assert len(writes) == 1, writes
    else:
        notes.click()
        rename_to_fail()
        expect(notes).to_have_attribute('aria-selected', 'true')
        dismiss.click()
        expect(notice).to_be_hidden()
        expect(notes).to_be_focused()
        tools.click()
        expect(shell).to_have_attribute('data-continuity', 'original')
        expect(notice).to_be_hidden()
        assert len(writes) == 1, writes

    page.close()


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(root))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None,
                )
                url = f'http://127.0.0.1:{server.server_port}/static/index.html'
                check_switching(browser, url, autosave=False)
                check_switching(browser, url, autosave=True)
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    print('PASS: switches without autosave, genuine save errors, dismissal, and terminal continuity')
