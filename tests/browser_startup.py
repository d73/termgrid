"""Headless check of startup states without spawning any real panes."""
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
        browser = p.chromium.launch(headless=True, channel='chrome')
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def mock(route):
            source = (root / 'static' / 'mock.js').read_text(encoding='utf-8')
            source += """
let calls = 0;
const original = MockTransport.prototype.bootstrap;
MockTransport.prototype.bootstrap = async function() {
  const data = await original.call(this);
  calls++;
  data.panes.find(p => p.id === 'planner').status = calls < 4 ? 'starting' : 'running';
  data.panes.find(p => p.id === 'writer').status = calls < 4 ? 'starting' : 'failed';
  return data;
};
"""
            route.fulfill(status=200, content_type='text/javascript', body=source)
        page.route('**/static/mock.js', mock)
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1')
        page.get_by_role('button', name='Team A').click()
        page.locator('[data-pane="planner"] .tile-status[data-status="starting"]').wait_for()
        page.locator('[data-pane="planner"] .tile-status[data-status="running"]').wait_for()
        page.locator('[data-pane="writer"] .tile-status[data-status="failed"]').wait_for()
        assert page.locator('[data-pane="writer"]').get_by_label('Start pane').count() == 1
        assert not errors, errors
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
