"""Run with python -m tests.browser_team_builder in a Playwright-enabled test environment."""

import os
import shutil
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from playwright.sync_api import sync_playwright

from backend.app_factory import create_app
from backend.layout_runtime import LayoutRuntime
from backend.team_store import TeamStore
from tests._test_paths import ROOT, TEMP


def exercise(page, root):
    def capture(step):
        output = os.environ.get("TERMGRID_TEAM_SCREENSHOTS")
        if output:
            page.screenshot(path=Path(output) / f"{step}.png")
        page.set_viewport_size({"width": 390, "height": 800})
        assert page.locator(".team-wizard").evaluate("el => el.scrollWidth <= el.clientWidth + 1"), step
        page.set_viewport_size({"width": 1250, "height": 850})

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.set_default_timeout(5000)
    click("Build a team")
    click("Use Trio preset")
    page.get_by_label("Model 3").fill("gpt-6.3-astra")
    page.get_by_label("Effort 3").select_option("medium")
    click("Save draft")
    page.reload()
    page.locator(".empty-state").wait_for()
    click("Teams")
    click("Resume draft")
    assert page.get_by_label("Model 3").input_value() == "gpt-6.3-astra"
    capture("members")
    click("Next →")
    page.get_by_label("Reporting structure").select_option("2")
    capture("reporting")
    click("Next →")
    click("Claude")
    page.get_by_label("Instructions", exact=True).fill("Check the patch before handoff.")
    page.locator(".team-wizard summary").click()
    page.locator(".team-wizard pre").get_by_text("Check the patch", exact=False).wait_for()
    capture("instructions")
    click("Approve & continue →")
    seats = page.locator(".seat")
    seats.first.wait_for()
    assert seats.first.locator("b").inner_text() == "Codex"
    seats.nth(1).click()
    seats.nth(2).click()
    page.locator(".seat").nth(1).get_by_text("Agy", exact=True).first.wait_for()
    page.mouse.move(0, 0)
    capture("layout")
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    capture("complete")
    assert not (root.parent / "Temp").exists()
    team = TeamStore(root).snapshot()["directory"]["teams"]["Trio"]
    assert team["order"] == ["Codex", "Agy", "Claude"]
    assert team["members"]["Claude"]["reportsTo"] == "Codex"
    click("Launch without project")
    page.get_by_text("Install or add these CLIs", exact=False).wait_for()
    click("Done")
    click("Teams")
    page.get_by_text("Trio", exact=True).wait_for()
    click("New team")
    page.get_by_label("Team name").fill("Second")
    page.get_by_label("Add existing").select_option("Claude")
    page.get_by_label("Job title 1").fill("Lead")
    page.get_by_text("Claude also belongs to Trio.", exact=True).wait_for()
    click("Next →")
    click("Next →")
    click("Approve & continue →")
    click("Save team")
    page.get_by_role("heading", name="Second is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["teams"]["Trio"] == team


def main():
    with TemporaryDirectory(dir=TEMP) as tmp, socket.socket() as sock:
        root = Path(tmp).resolve() / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        for filename in ("default.jsonc", "default.template.jsonc"):
            shutil.copyfile(ROOT / "config" / filename, config / filename)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = create_app()
        app.state.termgrid.port = port
        app.state.termgrid.selected_layout = LayoutRuntime(config / "default.jsonc", root)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", loop="asyncio"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        with (patch("backend.team_profiles.providers", return_value={}),
              patch("backend.control.start", side_effect=AssertionError("unexpected service launch"))):
            thread.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(executable_path=os.environ.get("TERMGRID_TEST_BROWSER"))
                    page = browser.new_page(viewport={"width": 1250, "height": 850}, color_scheme="dark")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{port}/")
                    try:
                        exercise(page, root)
                        assert not errors, errors
                    except Exception:
                        print(errors, ascii(page.locator("body").inner_text()[-1000:]))
                        raise
                    finally:
                        browser.close()
            finally:
                server.should_exit = True
                thread.join(timeout=5)


if __name__ == "__main__":
    main()
