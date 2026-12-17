"""Check fresh generic and configured AI layouts in a headless browser."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


root = Path(__file__).resolve().parent.parent
server = BrowserTestServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def mock(route):
            source = (root / 'static' / 'mock.js').read_text(encoding='utf-8')
            source += '''
const original = MockTransport.prototype.bootstrap;
MockTransport.prototype.bootstrap = async function() {
  const data = await original.call(this);
  if (new URLSearchParams(location.search).get('profile') !== 'generic') {
    data.panes = [{id:'cmd', title:'cmd', status:'running'}, {id:'powershell', title:'PowerShell', status:'running'}];
    data.settings.workspaces = [{id:'consoles', name:'Consoles', layout:{cmd:{x:0,y:0,w:6,h:12}, powershell:{x:6,y:0,w:6,h:12}}}];
  }
  return data;
};
'''
            route.fulfill(status=200, content_type='text/javascript', body=source)
        page.route('**/static/mock.js', mock)
        base = f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1'
        page.goto(base + '&profile=generic', wait_until='networkidle')
        assert page.locator('.launcher-tab').count() == 0
        assert page.get_by_role('heading', name='Add a pane to "Workspace"').is_visible()
        assert page.locator('.launcher-panel').is_hidden()
        page.goto(base, wait_until='networkidle')
        assert page.locator('.launcher-tab').count() == 0
        expect(page.get_by_role('button', name='Consoles', exact=True)).to_have_attribute('aria-selected', 'true')
        assert page.locator('[data-pane="cmd"]').is_visible()
        assert page.locator('[data-pane="powershell"]').is_visible()
        assert not errors, errors
        browser.close()
        print('PASS: blank generic workspace and two-pane Consoles workspace')
finally:
    server.shutdown(); server.server_close(); thread.join()
