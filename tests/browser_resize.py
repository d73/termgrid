"""Run the workspace fit scheduler against a controlled headless browser."""

import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
TEST_TRANSPORT = """
import { MockTransport as TestTransport } from './mock.js';
const resizeTest = window.resizeTest = { fits: [], sends: [], connections: {} };
const fit = FitAddon.FitAddon.prototype.fit;
FitAddon.FitAddon.prototype.fit = function() {
  const id = this._terminal.element.closest('.tile').dataset.pane;
  resizeTest.fits.push(id);
  return fit.call(this);
};
TestTransport.prototype.connect = (id, data, open, exit, owner, replayEnd, started) => {
  const connection = resizeTest.connections[id] = {
    open: false, reopen() { this.open = true; open(); }, owner, exit, started,
  };
  setTimeout(() => connection.reopen(), 0);
  return {
    send(message) {
      if (!connection.open) return false;
      if (typeof message !== 'string') return true;
      const { resize } = JSON.parse(message);
      if (resize) resizeTest.sends.push([id, resize]);
      return true;
    },
    close() { connection.open = false; },
  };
};
"""


def settle(page):
    page.evaluate("() => new Promise(resolve => { let frames = 4; function tick() { "
                  "if (--frames === 0) resolve(); else requestAnimationFrame(tick); } "
                  "requestAnimationFrame(tick); })")


def clear(page):
    page.evaluate("resizeTest.fits.length = resizeTest.sends.length = 0")


def sends(page, pane="planner"):
    return page.evaluate("id => resizeTest.sends.filter(([pane]) => pane === id).map(([, size]) => size)", pane)


handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT))
with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
                args=["--disable-gpu"],
            )
            page = browser.new_page(viewport={"width": 1280, "height": 760})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            app = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
            page.route("**/static/app.js", lambda route: route.fulfill(
                content_type="text/javascript", body=TEST_TRANSPORT + app,
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/static/index.html?mock=1", wait_until="networkidle")
            initial = sends(page)[-1]
            clear(page)
            page.evaluate("""() => {
              for (let i = 0; i < 10; i++) {
                resizeTest.connections.planner.owner(true);
                document.dispatchEvent(new Event('visibilitychange'));
              }
            }""")
            settle(page)
            assert page.evaluate("resizeTest.fits.length") == 4, "one fit pass for four active panes"
            assert page.evaluate("resizeTest.sends.length") == 0, "stable dimensions"

            clear(page)
            page.evaluate("""() => {
              Object.defineProperty(document, 'hidden', {configurable: true, value: true});
              document.dispatchEvent(new Event('visibilitychange'));
            }""")
            page.set_viewport_size({"width": 1050, "height": 660})
            settle(page)
            assert page.evaluate("resizeTest.fits.length") == 0
            assert not sends(page), "hidden document with measurable grid"
            page.evaluate("""() => {
              delete document.hidden;
              document.dispatchEvent(new Event('visibilitychange'));
            }""")
            settle(page)
            assert len(sends(page)) == 1 and sends(page)[0] != initial

            for axis in ("width", "height"):
                clear(page)
                page.evaluate("""axis => {
                  const grid = document.querySelector('.grid');
                  grid.style.padding = '0';
                  if (axis === 'height') grid.style.flex = 'none';
                  grid.style[axis] = '0px';
                }""", axis)
                settle(page)
                assert page.evaluate("resizeTest.fits.length") == 0, f"visible grid with zero {axis}"
                assert not sends(page)
                page.evaluate("document.querySelector('.grid').removeAttribute('style')")
                settle(page)
                assert page.evaluate("resizeTest.fits.includes('planner')"), f"grid {axis} restored"
                assert not sends(page), "restore same size without losing cache"

            clear(page)
            terminal = page.locator('[data-pane="planner"] > .terminal')
            terminal.evaluate("el => el.style.display = 'none'")
            page.set_viewport_size({"width": 1160, "height": 700})
            settle(page)
            assert not page.evaluate("resizeTest.fits.includes('planner')")
            assert not sends(page) and sends(page, "writer"), "only the collapsed container is skipped"
            terminal.evaluate("el => el.style.display = ''")
            settle(page)
            assert len(sends(page)) == 1, "individual container restoration refits"
            latest = sends(page)[0]

            clear(page)
            page.evaluate("resizeTest.connections.planner.owner(false)")
            page.set_viewport_size({"width": 1140, "height": 700})
            settle(page)
            assert not sends(page), "a read-only viewer never sends a resize"
            page.set_viewport_size({"width": 1160, "height": 700})
            settle(page)
            page.evaluate("resizeTest.connections.planner.owner(true)")
            settle(page)
            assert sends(page) == [latest], "ownership regain resends the same size"

            clear(page)
            page.evaluate("""() => {
              const conn = resizeTest.connections.planner;
              conn.open = false;
              conn.started();
            }""")
            settle(page)
            assert not sends(page), "closed sockets cannot record a successful send"
            page.evaluate("resizeTest.connections.planner.open = true")
            page.evaluate("resizeTest.connections.planner.owner(true)")
            settle(page)
            assert sends(page) == [latest], "a failed send leaves the size eligible for retry"
            page.evaluate("resizeTest.connections.planner.reopen()")
            settle(page)
            assert sends(page) == [latest, latest], "a reopened socket gets the same size"

            clear(page)
            page.evaluate("""() => {
              resizeTest.connections.planner.exit(0);
              resizeTest.connections.planner.started();
            }""")
            settle(page)
            assert sends(page) == [latest], "a restarted process gets the size on the retained owned socket"

            clear(page)
            page.get_by_role("button", name="Team B").click()
            settle(page)
            assert {pane for pane, _ in page.evaluate("resizeTest.sends")} == {
                "builder3", "builder4", "builder5", "builder6",
            }, "only the newly active workspace sends"
            page.get_by_role("button", name="Team A").click()
            settle(page)
            assert not sends(page), "returning to a workspace keeps its existing size cache"

            clear(page)
            handle = page.locator('[data-pane="planner"] .resize-se').bounding_box()
            x, y = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x - 90, y - 55, steps=5)
            settle(page)
            assert not sends(page), "no resize during a drag"
            page.mouse.up()
            settle(page)
            assert len(sends(page)) == 1 and sends(page)[0] != latest, "drag completion applies the final size"
            clear(page)
            page.locator('[data-action="retile"]').click()
            settle(page)
            assert sends(page) == [latest], "auto-retile reapplies the original dimensions"
            assert not errors, errors
            browser.close()
            print("PASS: coalesced fits, geometry guards, ownership/restart/reconnect, tabs, drag and auto-retile")
    finally:
        server.shutdown()
        thread.join()
