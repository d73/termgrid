"""Replay renders history without writing terminal replies back to the pane."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


def check_replies(page):
    page.wait_for_function('window.__termgridReplayReplies?.length >= 3')
    replies = page.evaluate('window.__termgridReplayReplies')
    assert len(replies) == 3, repr(replies)
    assert replies[0].startswith('\x1b]10;rgb:'), repr(replies)
    assert replies[1].startswith('\x1b]11;rgb:'), repr(replies)
    assert replies[2] == '\x1b[?1;2c', repr(replies)


root = Path(__file__).resolve().parent.parent
server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root)))
thread = Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER'))
        page = browser.new_page(viewport={'width': 1000, 'height': 700})
        url = f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1'
        page.goto(f'{url}&testReplay=1', wait_until='networkidle')
        check_replies(page)
        page.reload(wait_until='networkidle')
        check_replies(page)

        page.goto(f'{url}&testReplay=manual', wait_until='networkidle')
        pane = page.locator('[data-pane="planner"]')
        head = pane.locator('.tile-head').bounding_box()
        page.mouse.move(head['x'] + 50, head['y'] + 15)
        page.mouse.down()
        page.mouse.move(head['x'] + 90, head['y'] + 30, steps=5)
        page.locator('.drag-pill').wait_for()
        page.evaluate('''() => {
            window.mockReplay = detail => dispatchEvent(new CustomEvent('termgrid-mock-replay', {detail}));
            mockReplay({queries: true});
            mockReplay({end: true, queries: true});
        }''')
        assert page.evaluate('!window.__termgridReplayReplies?.length')
        page.mouse.up()
        check_replies(page)

        terminal = pane.locator('.xterm-helper-textarea')
        terminal.focus()
        page.evaluate('mockReplay({owner: false, queries: true})')
        page.keyboard.type('blocked')
        assert len(page.evaluate('window.__termgridReplayReplies')) == 3
        page.evaluate('mockReplay({owner: true})')
        page.keyboard.type('hello')
        assert page.evaluate('window.__termgridReplayReplies.slice(3).join(\'\')') == 'hello'
        print('PASS: replay and drag-buffered history stay silent; live queries and owner typing work')
        browser.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join()
