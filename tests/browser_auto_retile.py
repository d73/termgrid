"""Headless membership changes retile source and destination workspaces."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


class BrowserTestServer(ThreadingHTTPServer):
    request_queue_size = 32


root = Path(__file__).resolve().parent.parent
server = BrowserTestServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None)
        page = browser.new_page(viewport={'width': 1200, 'height': 800})
        page.goto(f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1', wait_until='networkidle')
        page.locator('[data-action="add-workspace"]').click()
        page.get_by_label('Workspace name').fill('Test workspace')
        page.get_by_role('button', name='Add Builder').click()
        page.get_by_label('Pane name').fill('Temporary pane')
        page.get_by_role('button', name='Create & start').click()
        temporary = page.locator('.tile').filter(has=page.get_by_text('Temporary pane', exact=True))
        temporary.get_by_role('button', name='Close pane').click()
        page.locator('.dialog-actions button[value="confirm"]').click()
        page.get_by_role('heading', name='Add a pane to "Test workspace"').wait_for()
        page.get_by_role('button', name='Team A').click()

        def slots():
            return page.locator('.grid .tile').evaluate_all(
                "els => Object.fromEntries(els.map(e => [e.dataset.pane, [e.style.gridColumn, e.style.gridRow]]))"
            )

        # Pointer move between tabs retiles both the source and destination.
        head = page.locator('[data-pane="planner"] .tile-head').bounding_box()
        target = page.get_by_role('button', name='Test workspace').bounding_box()
        page.mouse.move(head['x'] + 50, head['y'] + 15)
        page.mouse.down()
        page.mouse.move(target['x'] + target['width'] / 2, target['y'] + target['height'] / 2, steps=10)
        page.mouse.up()
        assert len(slots()) == 3 and all(row == '1 / span 12' for col, row in slots().values()), slots()
        page.get_by_role('button', name='Test workspace').click()
        assert slots()['planner'] == ['1 / span 12', '1 / span 12']

        # New pane fills half the workspace instead of displacing the old pane below it.
        page.get_by_role('button', name='Add pane', exact=True).first.click()
        page.get_by_role('radio', name='Planner').click()
        page.get_by_label('Pane name').fill('test-agent')
        page.get_by_role('button', name='Create & start').click()
        added = page.locator('.tile').filter(has=page.get_by_text('test-agent', exact=True))
        added.wait_for()
        pane_id = added.get_attribute('data-pane')
        assert slots()['planner'] == ['1 / span 6', '1 / span 12'], slots()
        assert slots()[pane_id] == ['7 / span 6', '1 / span 12'], slots()
        screenshot = os.environ.get('TERMGRID_RETILE_SCREENSHOT')
        if screenshot:
            page.screenshot(path=screenshot)

        # Removing the new pane expands the remaining pane to fill the workspace.
        added.get_by_role('button', name='Close pane').click()
        page.locator('.dialog-actions button[value="confirm"]').click()
        added.wait_for(state='detached')
        assert slots()['planner'] == ['1 / span 12', '1 / span 12'], slots()
        # A newly created pane can still be moved by the native drop path.
        page.get_by_role('button', name='Add pane', exact=True).first.click()
        page.get_by_role('radio', name='Planner').click()
        page.get_by_label('Pane name').fill('test-agent-2')
        page.get_by_role('button', name='Create & start').click()
        next_pane = page.locator('.tile').filter(has=page.get_by_text('test-agent-2', exact=True))
        next_pane.wait_for()
        assert slots()['planner'] == ['1 / span 6', '1 / span 12'], slots()
        page.get_by_role('button', name='Team A').evaluate("""(tab, id) => {
          const data = new DataTransfer(); data.setData('text/plain', id);
          tab.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: data}));
        }""", next_pane.get_attribute('data-pane'))
        assert slots()['planner'] == ['1 / span 12', '1 / span 12'], slots()
        page.get_by_role('button', name='Team A').click()
        assert len(slots()) == 4 and all(row.endswith('span 6') for col, row in slots().values()), slots()
        page.get_by_role('button', name='Test workspace').click()
        page.wait_for_timeout(400)
        page.reload(wait_until='networkidle')
        assert slots()['planner'] == ['1 / span 12', '1 / span 12'], slots()
        print('PASS: move, add, remove and persisted retiling')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
