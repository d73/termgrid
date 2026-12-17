"""Headless mock test. Set TERMGRID_TEST_BROWSER to use an installed Chromium browser."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


root=Path(__file__).resolve().parent.parent
s=BrowserTestServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(root)))
Thread(target=s.serve_forever,daemon=True).start()
try:
 with sync_playwright() as p:
  browser_path = os.environ.get('TERMGRID_TEST_BROWSER')
  b=p.chromium.launch(headless=True,executable_path=browser_path or None,args=['--disable-gpu'])
  page=b.new_page()
  page.goto(f'http://127.0.0.1:{s.server_port}/static/index.html?mock=1',wait_until='networkidle')
  page.get_by_role('button',name='Team B').click()
  page.get_by_role('button',name='Add pane',exact=True).first.click()
  name = page.get_by_label('Pane name')
  assert name.is_disabled() and name.input_value() == ''
  assert page.get_by_role('button', name='Create', exact=True).is_disabled()
  services = page.get_by_role('radiogroup', name='Services')
  cards = services.get_by_role('radio')
  assert cards.count() == 3
  assert services.locator('[role=radio][aria-checked=false]').count() == cards.count()
  planner = page.get_by_role('radio', name='Planner')
  assert planner.locator('.agent-badge path').get_attribute('d') == 'M4 5h16v14H4z M7 9l3 3-3 3 M12 16h4'
  planner.hover()
  assert page.get_by_role('dialog').get_by_role('tooltip').inner_text() == 'Create a Planner pane'
  planner.click()
  assert name.input_value() == 'Planner2'
  assert page.get_by_role('button',name='Create & start').is_enabled()
  name.fill(''); name.press_sequentially('a' * 81)
  assert len(name.input_value()) == 80
  page.get_by_role('radio',name='Planner').focus()
  page.keyboard.press('ArrowLeft')
  assert page.get_by_role('radio',name='Writer').get_attribute('aria-checked') == 'true'
  page.get_by_role('radio',name='Builder').click()
  page.get_by_label('Pane name').fill('Planner')
  assert page.get_by_role('button',name='Create & start').is_disabled()
  name.fill('Big Bird')
  assert page.get_by_text('Pane names cannot contain spaces.').is_visible()
  assert page.get_by_role('button',name='Create & start').is_disabled()
  name.fill('BigBird1')
  assert page.get_by_text('builder · Auto-start · Passes pane name').is_visible()
  assert page.get_by_role('button',name='Create & start').is_enabled()
  page.get_by_label('Pane name').press('Enter')
  tile = page.locator('.tile').filter(has=page.get_by_text('BigBird1', exact=True))
  tile.wait_for()
  assert tile.locator('.tile-agent-badge').get_attribute('data-template') == 'builder'
  pane_id = tile.get_attribute('data-pane')
  page.get_by_role('button',name='Add pane',exact=True).first.click()
  page.get_by_role('radio', name='Planner').click()
  page.get_by_label('Pane name').fill('bigbird1')
  assert page.get_by_text('That name is unavailable.').is_visible()
  assert page.get_by_role('button',name='Create & start').is_disabled()
  page.get_by_role('button', name='Cancel', exact=True).click()
  tile = page.locator(f'[data-pane="{pane_id}"]')
  tile.get_by_role('button', name='Configure pane').click()
  dialog = page.get_by_role('dialog')
  assert dialog.get_by_label('Pane name').input_value() == 'BigBird1'
  recipe = dialog.get_by_label('Recipe')
  assert recipe.input_value() == 'Builder'
  assert recipe.get_attribute('readonly') is not None
  dialog.get_by_label('Pane name').fill('Buildagent')
  dialog.get_by_role('button', name='Apply', exact=True).click()
  tile.get_by_text('Buildagent', exact=True).wait_for()
  tile.get_by_role('button', name='Configure pane').click()
  assert dialog.get_by_label('Pane name').input_value() == 'Buildagent'
  dialog.get_by_label('Pane name').fill('Discarded')
  dialog.get_by_role('button', name='Cancel', exact=True).click()
  assert tile.get_by_text('Buildagent', exact=True).is_visible()
  print('PASS: add and configure a catalog pane')
  b.close()
finally: s.shutdown()
