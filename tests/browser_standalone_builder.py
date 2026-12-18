"""Exercise the standalone launcher with a real loopback server and headless Chrome."""

import asyncio
import os
import shutil
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from backend.team_builder import serve_builder
from tests._test_paths import ROOT, TEMP


def exercise(url, profile):
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            profile, headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER"),
        )
        page = context.pages[0]
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)

        def click(name):
            page.get_by_role("button", name=name, exact=True).click()

        try:
            page.get_by_label("Name 1", exact=True).wait_for()
            assert not page.locator(".grid, .topbar, .xterm").count()
            assert page.request.get(url + "api/panes").status == 404
            assert page.request.post(url + "api/teams/create", data={}).status == 403
            assert page.evaluate("""async () => {
                const token = (await (await fetch('/api/bootstrap')).json()).sessionToken;
                return (await fetch('/api/teams/transition', {method:'POST', body:'{}',
                    headers:{'Content-Type':'application/json','X-Termgrid-Token':token}})).status;
            }""") == 404
            click("Use Trio preset")
            title = page.get_by_label("Job title 1", exact=True)
            title.fill("Release_Manager")
            with page.expect_response("**/api/teams/job-titles") as saved:
                title.press("Tab")
            assert saved.value.ok
            title.fill("Reviewer")
            click("Save draft")
            page.locator(".team-wizard").wait_for(state="detached")
            page.reload()
            click("Resume draft")
            assert page.locator('#team-titles option[value="Release_Manager"]').count() == 1
            assert page.get_by_label("Team name").input_value() == "Trio"
            click("Duplicate member 1")
            page.get_by_label("Name 4", exact=True).fill("Iris")
            click("Next →")
            page.get_by_label("Reporting structure").select_option("-2")
            for name, pair in (("Engineering", ("Claude", "Agy")), ("Quality", ("Codex", "Iris"))):
                for member in pair:
                    page.get_by_label("Select " + member, exact=True).check()
                page.once("dialog", lambda dialog, title=name: dialog.accept(title))
                if name == "Engineering":
                    page.keyboard.press("g")
                else:
                    page.locator('[data-drop="2"]').drag_to(page.locator('[data-drop="3"]'))
            page.locator('[data-drop="-4"]').drag_to(page.locator('[data-drop="-3"]'))
            assert page.get_by_label("Manager of Quality").input_value() == "-3"
            click("Next →")
            click("Approve & continue →")
            click("Save team")
            page.get_by_role("heading", name="Trio is ready").wait_for()
            assert not page.locator('[data-do="launch"]:visible, [data-do="projects"]:visible').count()
            click("Done")
            click("Saved teams and drafts")
            page.get_by_role("button", name="Edit Trio").wait_for()
            assert not page.locator('[data-do="launch"]:visible, [data-do="stop"]:visible').count()
            click("Edit Trio")
            click("Next →")
            assert page.get_by_label("Manager of Quality").input_value() == "-3"
            assert page.get_by_label("Manager of Iris").input_value() == "-4"
            groups = page.locator(".tree .group-box")
            assert groups.count() == 2
            for width in (390, 1280):
                page.set_viewport_size({"width": width, "height": 1050})
                assert groups.nth(0).bounding_box()["y"] + groups.nth(0).bounding_box()["height"] < (
                    groups.nth(1).bounding_box()["y"]
                )
                assert groups.evaluate_all("""groups => groups.every(group => {
                    const box = group.getBoundingClientRect();
                    const style = getComputedStyle(group);
                    return group.querySelectorAll('[data-group-member]').length === 2 &&
                        style.borderStyle === 'solid' && style.borderColor === 'rgb(0, 0, 0)' &&
                        [...group.querySelectorAll('.node')].every(node => {
                            const row = node.getBoundingClientRect();
                            return row.left >= box.left && row.right <= box.right && row.bottom <= box.bottom;
                        });
                })""")
            if output := os.environ.get("TERMGRID_TEAM_SCREENSHOTS"):
                page.locator(".team-wizard").screenshot(path=Path(output) / "groups.png")
            quality = page.locator('[data-drop="-4"]')
            for key in ("Delete", "Backspace"):
                quality.locator("b").click()
                page.keyboard.press(key)
                assert groups.count() == 1
                click("Undo")
                assert groups.count() == 2
            for row, direction in ((quality, 1), (page.locator('[data-drop="3"]'), -1)):
                box = row.bounding_box()
                x, y = box["x"] + 230, box["y"] + 20
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + direction * 180, y, steps=10)
                page.mouse.up()
                assert row.locator("select").input_value() == "-1"
                click("Undo")
            assert not errors, errors
        except Exception:
            print(errors, ascii(page.locator("body").inner_text()[-900:]))
            raise
        finally:
            context.close()


def main():
    with TemporaryDirectory(dir=TEMP) as tmp, socket.socket() as sock:
        root = Path(tmp) / "TermGrid"
        shutil.copytree(ROOT / "tests/fixtures/onboarding", root / "config")
        shutil.copyfile(ROOT / "config/default.template.jsonc", root / "config/default.template.jsonc")
        sock.bind(("127.0.0.1", 0))
        with (
            patch("backend.team_builder.open_app") as launch,
            patch("backend.api.team_routes.providers", return_value={}),
            patch("backend.control.start") as service,
        ):
            launch.side_effect = lambda url, profile: Browser(url, profile)
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(serve_builder(root, sock))
            service.assert_not_called()
            assert (root / "config/teams/Trio/start.jsonc").is_file()


class Browser:
    def __init__(self, url, profile):
        self.url = url
        self.profile = profile

    def wait(self):
        exercise(self.url, self.profile)


if __name__ == "__main__":
    main()
