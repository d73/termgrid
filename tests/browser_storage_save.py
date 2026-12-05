"""Verify the first Settings save and a fresh default launch in an isolated app."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from _test_paths import TEMP
from layout_fixture import RetryTemporaryDirectory, isolated_app


@contextmanager
def run_server(app, port):
    base = f'http://127.0.0.1:{port}'
    record_path = app / 'data' / 'default' / f'.termgrid-control-{port}.json'
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith('TERMGRID_')}
    log_path = app.parent / 'service.log'
    with log_path.open('wb') as stream:
        process = subprocess.Popen([sys.executable, '-B', '-m', 'backend.service'],
                                   cwd=app, env=env, stdin=subprocess.DEVNULL,
                                   stdout=stream, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

        def control(action, *, data=None):
            token = json.loads(record_path.read_text(encoding='utf-8'))['token']
            request = Request(base + '/api/control/' + action, data=data,
                              headers={'X-Control-Token': token, 'Content-Type': 'application/json'})
            with urlopen(request, timeout=3) as response:
                return json.load(response)

        try:
            deadline = time.monotonic() + 12
            while True:
                try:
                    control('status')
                    break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(f'Disposable server failed to start. See {log_path}') from None
                    time.sleep(.1)
            yield base, control
            assert control('stop', data=b'{}')['ok']
            assert process.wait(timeout=10) == 0
        finally:
            if process.poll() is None:
                try:
                    control('stop?force=true', data=b'{}')
                    process.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait(timeout=5)


def save_settings(page, font, *, save_on_edit):
    page.get_by_role('button', name='Settings', exact=True).click()
    page.get_by_label('Terminal font size').fill(str(font))
    page.get_by_role('tab', name='Behavior').click()
    page.get_by_role('switch', name='Save layout on edit').set_checked(save_on_edit)
    with page.expect_response(lambda response: response.url.endswith('/api/settings') and
                              response.request.method == 'PUT') as put:
        page.locator('.dialog button[value="confirm"]').click()
    return put.value


def verify(browser, app, shipped, personal, port):
    original = shipped.read_bytes()
    with run_server(app, port) as (base, control):
        assert Path(control('status')['layoutPath']) == shipped
        assert not personal.exists()
        first, stale = browser.new_page(), browser.new_page()
        for page in (first, stale):
            with page.expect_response('**/api/bootstrap'):
                page.goto(base)
        response = save_settings(first, 18, save_on_edit=False)
        assert response.ok
        assert response.json()['settings']['fontSize'] == 18
        assert Path(control('status')['layoutPath']) == shipped
        assert shipped.read_bytes() == original
        saved = personal.read_bytes()
        assert saved.startswith(b'// Disposable shipped layout')

        response = save_settings(stale, 19, save_on_edit=True)
        assert response.status == 409
        assert response.json()['detail']['code'] == 'layout_conflict'
        expect(stale.locator('.notice')).to_contain_text('another tab')
        assert personal.read_bytes() == saved
        first.close()
        stale.close()

    with run_server(app, port) as (base, control):
        assert Path(control('status')['layoutPath']) == personal
        page = browser.new_page()
        with page.expect_response('**/api/bootstrap') as bootstrap:
            page.goto(base)
        data = bootstrap.value.json()
        assert data['profile'] == 'default'
        assert data['settings']['fontSize'] == 18
        assert data['settings']['saveLayoutOnEdit'] is False
        page.get_by_role('button', name='Settings', exact=True).click()
        expect(page.get_by_label('Terminal font size')).to_have_value('18')
        page.get_by_role('tab', name='Behavior').click()
        expect(page.get_by_role('switch', name='Save layout on edit')).not_to_be_checked()
        assert shipped.read_bytes() == original and personal.read_bytes() == saved
        page.close()


if __name__ == '__main__':
    with RetryTemporaryDirectory(prefix='termgrid-storage-browser-', dir=TEMP) as directory:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        app = isolated_app(Path(directory).resolve())
        layouts = app / 'config' / 'layouts'
        layouts.mkdir(exist_ok=True)
        shipped = layouts / 'default.jsonc'
        personal = layouts / 'default.local.jsonc'
        shipped.write_text('// Disposable shipped layout\n' + json.dumps({
            'profile': 'default', 'port': port, 'keep_running_without_browser': True,
            'workspaces': [{'workspace': 'Workspace', 'panes': []}],
        }), encoding='utf-8')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER'))
            verify(browser, app, shipped, personal, port)
            browser.close()
    print('PASS: first Settings save, stale tab, preserved shipped bytes and control identity, personal default restart')
