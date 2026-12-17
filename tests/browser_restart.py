"""Verify restart confirmation without touching real terminals."""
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
        page = browser.new_page()
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        page.evaluate("""async () => {
          const {MockTransport} = await import('/static/mock.js');
          window.restarts = 0;
          MockTransport.prototype.action = async () => { window.restarts++; return true; };
        }""")
        restart = page.get_by_label('Restart pane', exact=True).first
        restart.click()
        dialog = page.locator('.dialog')
        assert dialog.locator('.dialog-title').inner_text().startswith('Restart pane “')
        assert dialog.get_by_label('Cancel restart').get_attribute('title') == 'Cancel restart'
        assert dialog.get_by_label('Restart pane').get_attribute('title') == 'Restart pane'
        title_box = dialog.locator('.dialog-title').bounding_box()
        actions_box = dialog.locator('.dialog-actions').bounding_box()
        assert abs(title_box['y'] + title_box['height']/2 - actions_box['y'] - actions_box['height']/2) < 2
        page.keyboard.press('Escape')
        assert not dialog.is_visible() and page.evaluate('window.restarts') == 0
        restart.click()
        dialog.get_by_label('Cancel restart').click()
        assert page.evaluate('window.restarts') == 0
        restart.click()
        dialog.dispatch_event('keydown', {
            'key': 'Enter', 'isComposing': True, 'bubbles': True, 'cancelable': True,
        })
        assert dialog.is_visible() and page.evaluate('window.restarts') == 0
        page.keyboard.press('Enter')
        page.wait_for_function('window.restarts === 1')
        restart.click()
        dialog.get_by_label('Restart pane').click()
        page.wait_for_function('window.restarts === 2')
        page.evaluate("""async () => {
          const {MockTransport} = await import('/static/mock.js');
          window.replayWrites = [];
          const originalWrite = Terminal.prototype.write;
          Terminal.prototype.write = function(data, callback) {
            window.replayWrites.push(typeof data === 'string' ? data : new TextDecoder().decode(data));
            return originalWrite.call(this, data, callback);
          };
          MockTransport.prototype.action = async id => ({pane: {id, status: 'exited'}});
          MockTransport.prototype.connect = (id, data, open, exit, ownership, replayEnd) => {
            const timer = setTimeout(() => {
              open(); ownership(false); data(new TextEncoder().encode('early failure\\r\\n'));
              replayEnd(); exit(window.exitCode ?? 1);
            }, 10);
            return {send() {}, close() { clearTimeout(timer); }};
          };
        }""")
        restart.click()
        dialog.get_by_label('Restart pane').click()
        page.wait_for_function("window.replayWrites.some(s => s.includes('early failure')) && window.replayWrites.some(s => s.includes('Process exited (code 1)'))")
        page.evaluate("window.exitCode = 130")
        restart.click()
        dialog.get_by_label('Restart pane').click()
        page.wait_for_function("window.replayWrites.some(s => s.includes('Stopped by Ctrl+C. Use Restart in the header.'))")
        restart.focus()
        assert restart.evaluate("button => button === document.activeElement && !button.disabled && button.tabIndex >= 0")
        page.evaluate("""async () => {
          const {MockTransport} = await import('/static/mock.js');
          MockTransport.prototype.action = async id => ({pane: {id, status: 'running'}});
          MockTransport.prototype.connect = (id, data, open, exit, ownership, replayEnd) => {
            const timer = setTimeout(() => {
              open(); ownership(false); data(new TextEncoder().encode('fresh terminal')); replayEnd();
            }, 10);
            return {send() {}, close() { clearTimeout(timer); }};
          };
        }""")
        page.keyboard.press('Enter')
        dialog.get_by_label('Restart pane').click()
        page.wait_for_function("window.replayWrites.some(s => s.includes('fresh terminal'))")
        browser.close()
        print('PASS: restart dialog and exited pane output replay')
finally:
    server.shutdown(); server.server_close(); thread.join()
