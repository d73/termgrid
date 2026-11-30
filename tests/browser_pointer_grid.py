"""Exercise pointer resize and drag saves with real CSS and a disposable TermGrid server."""

import contextlib
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from backend.instance import Profile
from backend.jsonc import Document
from tests._test_paths import ROOT, TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout


def is_save(message):
    return message.url.endswith("/api/settings") and message.method == "PUT"


def assert_saved(response, layout, expected):
    settings = response.request.post_data_json["settings"]
    payloads = [workspace["layout"] for workspace in settings["workspaces"]]
    assert response.ok, (response.status, response.text(), payloads)
    assert all(type(value) is int for payload in payloads for rect in payload.values() for value in rect.values())
    assert payloads[0]["Claude"] == expected
    stored = [workspace["layout"] for workspace in Document(layout).root.value["workspaces"]]
    assert stored == payloads, stored
    return settings


def center(locator):
    box = locator.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def check_pointer_layout(browser, base, layout):
    page = browser.new_page(viewport={"width": 1280, "height": 760})
    errors, saves = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: saves.append(request.post_data_json) if is_save(request) else None)
    page.goto(base)
    tile = page.locator('[data-pane="Claude"]')
    expect(tile).to_be_visible()
    grid = page.locator(".grid")
    row_expression = grid.evaluate("grid => getComputedStyle(grid).gridAutoRows")
    # Measure the test displacement independently from the implementation, using Claude's rendered span.
    x_step, y_step = tile.evaluate("""tile => {
      const {columnGap, rowGap} = getComputedStyle(tile.parentElement);
      return [(tile.getBoundingClientRect().width + parseFloat(columnGap)) / 5,
              (tile.getBoundingClientRect().height + parseFloat(rowGap)) / 4];
    }""")
    north = tile.locator(".resize-n")
    start_x, start_y = center(north)
    with page.expect_response(lambda response: is_save(response.request)) as resize:
        page.mouse.move(start_x, start_y)
        page.mouse.down()
        page.mouse.move(start_x, start_y - y_step)
        page.mouse.up()
    resized = {"x": 3, "y": 1, "w": 5, "h": 5}
    assert_saved(resize.value, layout, resized)
    expect(tile).to_have_css("grid-row-start", "2")
    expect(tile).to_have_css("grid-row-end", "span 5")

    # Drop in open space, avoiding the edge docking and pane swap paths.
    drag_x, drag_y = tile.locator(".tile-head").evaluate("""head => {
      const rect = head.getBoundingClientRect();
      return [rect.left + 55, rect.top + 15];
    }""")
    page.mouse.move(drag_x, drag_y)
    page.mouse.down()
    page.mouse.move(drag_x + 3 * x_step, drag_y + 4 * y_step)
    expect(grid.locator(".grid-preview")).to_have_css("grid-row-start", "6")
    with page.expect_response(lambda response: is_save(response.request)) as drag:
        page.mouse.up()
    moved = {"x": 6, "y": 5, "w": 5, "h": 5}
    assert_saved(drag.value, layout, moved)

    for invalid_css in ("display: none", "grid-auto-rows: 0px; row-gap: 0px"):
        start_x, start_y = center(north)
        page.mouse.move(start_x, start_y)
        page.mouse.down()
        grid.evaluate("(grid, css) => grid.style.cssText = css", invalid_css)
        page.mouse.move(start_x, start_y - y_step)
        page.mouse.up()
        grid.evaluate("grid => grid.style.cssText = ''")
        expect(tile).to_have_css("grid-row-start", "6")
        expect(tile).to_have_css("grid-row-end", "span 5")

    # A valid preview must not be committed if the grid disappears before release.
    tile_box = tile.locator(".tile-head").bounding_box()
    drag_x, drag_y = tile_box["x"] + 55, tile_box["y"] + 15
    page.mouse.move(drag_x, drag_y)
    page.mouse.down()
    page.mouse.move(drag_x - x_step, drag_y + y_step)
    expect(grid.locator(".grid-preview")).to_have_css("grid-row-start", "7")
    grid.evaluate("grid => grid.style.display = 'none'")
    page.mouse.up()
    grid.evaluate("grid => grid.style.display = ''")
    expect(grid.locator(".grid-preview")).to_have_count(0)
    expect(tile).to_have_css("grid-row-start", "6")
    assert Document(layout).root.value["workspaces"][0]["layout"]["Claude"] == moved
    assert len(saves) == 2, saves

    # Unrelated saves after the rejected gesture must preserve valid coordinates across workspaces.
    with page.expect_response(lambda response: is_save(response.request)) as switched:
        page.get_by_role("button", name="Second workspace").click()
    assert_saved(switched.value, layout, moved)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_label("Terminal font size").fill("16")
    with page.expect_response(lambda response: is_save(response.request)) as preferences:
        page.locator('.dialog button[value="confirm"]').click()
    settings = assert_saved(preferences.value, layout, moved)
    assert settings["fontSize"] == 16
    assert len(saves) == 4, saves
    assert not errors, errors
    print(f"PASS: resize, open drop, and later saves persisted integers; invalid geometry skipped ({row_expression})")


def main():
    with RetryTemporaryDirectory(prefix="termgrid-pointer-grid-", dir=TEMP) as temp:
        directory = Path(temp)
        source = Path(os.environ.get("TERMGRID_SERVER_ROOT", ROOT))
        app = isolated_app(directory, source=source)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        profile_name = "pointer-grid"
        layout = write_layout(directory, [{
            "workspace": "Pointers",
            "panes": [
                {"id": "Claude", "name": "Claude", "template": "terminal"},
                {"id": "other", "name": "Other", "template": "terminal"},
            ],
            "layout": {
                "Claude": {"x": 3, "y": 2, "w": 5, "h": 4},
                "other": {"x": 0, "y": 0, "w": 3, "h": 3},
            },
        }, {
            "workspace": "Second workspace",
            "panes": [{"id": "second", "name": "Second pane", "template": "terminal"}],
            "layout": {"second": {"x": 0, "y": 0, "w": 12, "h": 8}},
        }], profile=profile_name, port=port, keep_running=True)
        profile = Profile(app, layout, profile_name)
        base = f"http://127.0.0.1:{port}"
        env = os.environ | {
            "TERMGRID_INSTANCE_CONFIG": str(layout),
            "TERMGRID_STATIC_DIR": str(app / "static"),
        }
        server = subprocess.Popen(
            [sys.executable, "-B", "-m", "backend.service"], cwd=app, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    with urlopen(base + "/api/health", timeout=1) as response:
                        assert response.status == 200
                    break
                except OSError:
                    if server.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Isolated TermGrid failed to start") from None
                    time.sleep(0.1)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER") or None,
                    args=["--disable-gpu"],
                )
                check_pointer_layout(browser, base, layout)
                browser.close()
        finally:
            if server.poll() is None:
                with contextlib.suppress(OSError, RuntimeError, subprocess.TimeoutExpired):
                    instance = profile.find(deadline=time.monotonic() + 2)
                    if instance and instance.stop(force=False):
                        server.wait(timeout=10)
            if server.poll() is None:
                server.kill()
                server.wait(timeout=5)


if __name__ == "__main__":
    main()
