"""Verify read-only layouts and session edits through a headless browser and isolated service."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

from _test_paths import TEMP
from layout_fixture import RetryTemporaryDirectory, isolated_app
from playwright.sync_api import expect, sync_playwright


@contextmanager
def run_server(app, port):
    base = f'http://127.0.0.1:{port}'
    record_path = app / 'logs' / 'runtime' / 'default' / f'.termgrid-control-{port}.json'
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


def set_font(page, font):
    page.get_by_role('button', name='Settings', exact=True).click()
    page.locator('[data-section=appearance]').click()
    with page.expect_response(lambda response: response.url.endswith('/api/settings') and
                              response.request.method == 'PUT') as put:
        page.get_by_label('TermGrid terminal font size', exact=True).fill(str(font))
    return put.value


def snapshot_config(app):
    return {path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in (app / 'config').rglob('*.jsonc')}


def verify(browser, app, selected, personal, port, *, external_edit):
    original = snapshot_config(app)
    with run_server(app, port) as (base, control):
        assert Path(control('status')['layoutPath']) == selected
        current, stale = browser.new_page(), browser.new_page()
        for page in (current, stale):
            page.goto(base)
            expect(page.get_by_role('button', name='Workspace', exact=True)).to_be_visible()

        response = set_font(current, 18)
        assert response.ok
        assert response.json()['settings']['fontSize'] == 18
        assert 'saveLayoutOnEdit' not in response.json()['settings']
        assert snapshot_config(app) == original

        response = set_font(stale, 19)
        assert response.status == 409
        assert response.json()['detail']['code'] == 'layout_conflict'
        expect(stale.locator('.notice')).to_contain_text('another tab')
        current.get_by_role('button', name='Workspace', exact=True).press('F2')
        name = current.get_by_role('textbox', name='Tab name')
        name.fill('Session workspace')
        with current.expect_response(lambda response: response.url.endswith('/api/settings')) as layout_edit:
            name.press('Enter')
        assert layout_edit.value.ok

        bootstrap = current.request.get(base + '/api/bootstrap').json()
        for size in (20, 21):
            settings = bootstrap['settings'] | {'fontSize': size}
            saved = current.request.put(base + '/api/settings',
                                        headers={'Origin': base, 'X-Termgrid-Token': bootstrap['sessionToken']},
                                        data={'settings': settings, 'revision': bootstrap['revision']})
            assert saved.ok
            bootstrap['revision'] = saved.json()['revision']
            assert saved.json()['settings']['fontSize'] == settings['fontSize']
            assert saved.json()['settings']['workspaces'][0]['name'] == 'Session workspace'
            assert snapshot_config(app) == original
        assert Path(control('status')['layoutPath']) == selected
        if external_edit:
            selected.write_bytes(selected.read_bytes().replace(b'"Workspace"', b'"Operator workspace"'))
            original = snapshot_config(app)
            conflict = set_font(current, 22)
            assert conflict.status == 409
            assert conflict.json()['detail']['code'] == 'layout_conflict'
            assert snapshot_config(app) == original
        current.close()
        stale.close()

    assert snapshot_config(app) == original
    with run_server(app, port) as (base, control):
        assert Path(control('status')['layoutPath']) == selected
        page = browser.new_page()
        with page.expect_response('**/api/bootstrap') as bootstrap:
            page.goto(base)
        settings = bootstrap.value.json()['settings']
        # Preferences survive layout edits. Workspace changes require a matching layout hash.
        assert settings['fontSize'] == 21
        assert settings['workspaces'][0]['name'] == ('Operator workspace' if external_edit else 'Session workspace')
        page.close()
    assert snapshot_config(app) == original
    assert personal.exists() == (selected == personal)


if __name__ == '__main__':
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER'))
        for mode in ('shipped', 'personal', 'external edit'):
            with RetryTemporaryDirectory(prefix='termgrid-storage-browser-', dir=TEMP) as directory:
                with socket.socket() as listener:
                    listener.bind(('127.0.0.1', 0))
                    port = listener.getsockname()[1]
                app = isolated_app(Path(directory).resolve())
                shipped = app / 'config' / 'default.jsonc'
                personal = app / 'config' / 'layouts' / 'default.local.jsonc'
                selected = shipped if mode == 'shipped' else personal
                selected.parent.mkdir(exist_ok=True)
                selected.write_text('// Disposable layout\n' + json.dumps({
                    'profile': 'default', 'port': port, 'keep_running_without_browser': True,
                    'workspaces': [{'workspace': 'Workspace', 'panes': []}],
                }), encoding='utf-8')
                verify(browser, app, selected, personal, port, external_edit=mode == 'external edit')
                print(f'PASS: {mode} kept config bytes and mtime through edits, settings changes, exit and restart')
        browser.close()
