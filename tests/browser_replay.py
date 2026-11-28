from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright
import os
root=Path(__file__).resolve().parent.parent
server=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(root)))
Thread(target=server.serve_forever,daemon=True).start()
try:
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=True,executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None,args=['--disable-gpu'])
  page=browser.new_page()
  page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1&testReplay=1',wait_until='networkidle')
  page.wait_for_function('window.__termgridReplayReplies?.length >= 2')
  replies=page.evaluate('window.__termgridReplayReplies')
  assert len(replies)==2,repr(replies)
  assert replies[0].startswith('\x1b]10;rgb:') and replies[1].startswith('\x1b]11;rgb:'),repr(replies)
  page.locator('[data-pane="planner"] .xterm-helper-textarea').focus()
  page.keyboard.type('hello')
  page.wait_for_function("window.__termgridReplayReplies.includes('h')")
  print('PASS: historical queries suppressed, live queries and keyboard input forwarded')
  browser.close()
finally: server.shutdown()
