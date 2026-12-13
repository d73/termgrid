"""Headless loading, failure and independent terminal attachment without real CLIs."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from backend.launcher import StartupWindow


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = os.environ.get('TERMGRID_TEST_STARTUP_SCREENSHOTS')


def capture(page, name):
    if SNAPSHOTS:
        folder = Path(SNAPSHOTS)
        folder.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=folder / f'{name}.png', animations='disabled')


class GridHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/':
            self.send_response(302)
            self.send_header('Location', '/static/index.html?mock=1&testReplay=manual')
            self.end_headers()
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


def loading_to_grid(page, server):
    window = StartupWindow('dChatroom', notify_picker=lambda: None, sync_expected=True)
    try:
        page.goto(window.url)
        expect(page.get_by_role('heading', name='Starting TermGrid…')).to_be_visible()
        expect(page.get_by_text('Rules ready', exact=True)).to_be_visible()
        expect(page.get_by_text('dChatroom ready', exact=True)).to_be_visible()
        window.report(window.attempt, 'sync', 'started')
        expect(page.get_by_text('Syncing instructions…', exact=True)).to_be_visible()
        capture(page, 'job252-loading')
        window.report(window.attempt, 'sync', 'passed')
        window.report(window.attempt, 'service', 'started')
        expect(page.get_by_text('Starting TermGrid service…', exact=True)).to_be_visible()
        window.ready(server.server_port)
        expect(page.get_by_role('button', name='Team A')).to_be_visible()
        assert page.context.pages == [page], 'the startup page must navigate the same tab'
    finally:
        window.close()


def pane_states(page):
    page.get_by_role('button', name='Team A').click()
    planner = page.locator('[data-pane="planner"] .pane-launch-status')
    writer = page.locator('[data-pane="writer"] .pane-launch-status')
    expect(planner).to_have_text('Starting Planner…')
    expect(writer).to_have_text('Starting Writer…')
    capture(page, 'job252-panes-starting')
    page.evaluate("window.fixtureWriter = 'failed'")
    expect(writer).to_have_text('Writer could not start.')
    expect(writer).to_have_attribute('role', 'alert')
    expect(planner).to_have_text('Starting Planner…')
    page.evaluate("window.fixturePlanner = 'running'")
    expect(planner).to_have_text('Started Planner — attaching terminal…')
    expect(writer).to_have_text('Writer could not start.')
    capture(page, 'job252-pane-attaching')
    page.wait_for_function("window.fixturePlannerReplayReady === true")
    page.evaluate("window.dispatchEvent(new CustomEvent('termgrid-mock-replay', {detail: {owner: true, end: true}}))")
    expect(planner).to_be_hidden()
    expect(writer).to_have_text('Writer could not start.')
    assert 'private diagnostic' not in page.locator('[data-pane="writer"]').inner_text()


def startup_failure(page):
    window = StartupWindow('dChatroom', notify_picker=lambda: None, sync_expected=True)
    try:
        page.goto(window.url)
        window.report(window.attempt, 'sync', 'started')
        expect(page.get_by_text('Syncing instructions…', exact=True)).to_be_visible()
        window.report(window.attempt, 'sync', 'timeout')
        window.failed()
        expect(page.get_by_role('heading', name='Couldn’t start TermGrid')).to_be_visible()
        expect(page.get_by_role('alert')).to_have_text(
            'Instruction sync did not finish within 30 seconds. No service or agent panes were started.'
        )
        assert page.url == window.url
        capture(page, 'job252-sync-failure')
    finally:
        window.close()


def main():
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(GridHandler, directory=str(ROOT)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, channel='chrome')
            page = browser.new_page(viewport={'width': 1100, 'height': 740})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def fake_startup(route):
                source = (ROOT / 'static' / 'mock.js').read_text(encoding='utf-8')
                listener = "window.addEventListener('termgrid-mock-replay', replayListener);"
                delay = "}, 50);"
                assert source.count(listener) == source.count(delay) == 1
                # Only Planner uses manual replay. Delay its connection to exercise the race
                # between rendering the attaching status and installing the replay listener.
                source = source.replace(listener, listener + " window.fixturePlannerReplayReady = true;")
                source = source.replace(delay, "}, replayMode === 'manual' ? 600 : 50);")
                source += """
const original = MockTransport.prototype.bootstrap;
MockTransport.prototype.bootstrap = async function() {
  const data = await original.call(this);
  data.panes.find(p => p.id === 'planner').status = window.fixturePlanner || 'starting';
  const writer = data.panes.find(p => p.id === 'writer');
  writer.status = window.fixtureWriter || 'starting';
  writer.startError = 'private diagnostic';
  return data;
};
"""
                route.fulfill(status=200, content_type='text/javascript', body=source)

            page.route('**/static/mock.js', fake_startup)
            loading_to_grid(page, server)
            pane_states(page)
            startup_failure(page)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    print('PASS: splash stages, same-window grid, independent pane attachment, sanitized failure')


if __name__ == '__main__':
    main()
