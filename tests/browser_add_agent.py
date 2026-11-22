from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parent.parent
s=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(root)))
Thread(target=s.serve_forever,daemon=True).start()
try:
 with sync_playwright() as p:
  b=p.chromium.launch(headless=True,executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',args=['--disable-gpu'])
  page=b.new_page()
  page.goto(f'http://127.0.0.1:{s.server_port}/static/index.html?mock=1',wait_until='networkidle')
  page.get_by_role('button',name='Team B').click()
  page.get_by_role('button',name='Add pane',exact=True).first.click()
  page.get_by_role('radio',name='Claude').focus()
  page.keyboard.press('ArrowRight')
  assert page.get_by_role('radio',name='Agy').get_attribute('aria-checked') == 'true'
  page.get_by_role('radio',name='Codex').click()
  page.get_by_label('Agent name').fill('INVALID')
  assert page.get_by_role('button',name='Create & start').is_disabled()
  page.get_by_label('Agent name').fill('t-c3')
  assert page.get_by_text('Chat identity: @t-c3').is_visible()
  page.get_by_label('Agent name').press('Enter')
  page.locator('[data-pane="agent-t-c3"]').wait_for()
  assert page.locator('[data-pane="agent-t-c3"] .role-icon').get_attribute('data-role')=='codex'
  print('PASS: choose role and name, create pane, render role icon')
  b.close()
finally: s.shutdown()
