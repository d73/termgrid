"""Exercise the standalone launcher with a real loopback server and headless Chrome."""

import asyncio
import os
import shutil
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import ANY, patch

from playwright.sync_api import sync_playwright

from backend.team_builder import serve_builder
from backend.team_store import TeamStore
from tests.test_teams import directory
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
            page.get_by_role("heading", name="Team Builder").wait_for()
            wizard = page.locator(".team-wizard")
            assert "No active team" not in wizard.inner_text()
            assert not wizard.locator('[data-do="agents"], [data-do="import"]').count()
            for label in ("Refresh", "Create team"):
                control = wizard.get_by_role("button", name=label, exact=True)
                assert control.locator("svg").count() == 1 and control.get_attribute("title") == label
            assert wizard.get_by_role("checkbox", name="Open meeting space as the first workspace tab",
                                      exact=True).is_checked()
            assert wizard.locator(".team-entry").last.bounding_box()["y"] < wizard.locator(".chat-first").bounding_box()["y"]
            assert wizard.locator("footer button").all_text_contents() == ["Exit"]
            def running(route):
                response = route.fetch()
                route.fulfill(response=response, json={**response.json(), "activeTeams": ["Alpha"]})

            first = wizard.locator("[data-chat-first]")
            first.uncheck()
            page.route("**/api/teams", running)
            alpha = wizard.locator(".team-entry").filter(has_text="Alpha")
            alpha.get_by_text("Running", exact=True).wait_for()
            assert not first.is_checked()
            page.unroute("**/api/teams", running)
            alpha.get_by_role("button", name="Rename Alpha").wait_for()
            assert not first.is_checked()
            with page.expect_response("**/api/teams"):
                click("Refresh")
            page.evaluate("window.chrome.webview = {postMessage: msg => window.exitRequest = msg}")
            click("Exit")
            assert page.evaluate("window.exitRequest") == "exit-team-builder"
            click("Create team")
            page.get_by_label("Team name").wait_for()
            click("Team Builder")
            click("Edit Alpha")
            page.get_by_label("Name 1", exact=True).wait_for()
            assert not wizard.locator("footer [data-do=manage]").count()
            for text in ("Imported pane IDs", "detected", "Use a single role name", "No active team"):
                assert text not in wizard.inner_text()
            click("Cancel")
            click("Edit Beta")
            page.get_by_label("AI 1", exact=True).wait_for()
            page.keyboard.press("Escape")
            click("Edit Beta")
            ai = page.get_by_label("AI 1", exact=True)
            ai.wait_for()
            assert ai.evaluate("el => el === document.activeElement")
            ai.press("ArrowUp")
            assert ai.input_value() == "claude"
            page.keyboard.press("ArrowDown")
            assert ai.input_value() == "codex"
            page.keyboard.press("a")
            assert ai.input_value() == "agy"
            page.keyboard.press("ArrowDown")
            page.keyboard.press("ArrowDown")
            assert ai.input_value() == "codex"
            for key in ("Enter", "Space"):
                ai.press(key)
                page.keyboard.press("Escape")
                assert ai.evaluate("el => el === document.activeElement")
            for label in ("Model 1", "Effort 1", "Job title 1", "Availability of Lee",
                          "Duplicate member 1", "Remove member 1", "AI 2"):
                page.keyboard.press("Tab")
                assert page.get_by_label(label, exact=True).evaluate("el => el === document.activeElement"), label
            page.once("dialog", lambda dialog: dialog.accept())
            click("Cancel")
            click("Edit Alpha")
            click("Next →")
            chart = wizard.locator(".chart")
            chart.hover()
            page.mouse.wheel(0, -120)
            wizard.get_by_text("110%", exact=True).wait_for()
            page.mouse.wheel(0, 120)
            wizard.get_by_text("100%", exact=True).wait_for()
            page.get_by_label("Reporting structure").select_option("-2")
            wizard.locator(".tree").hover()
            page.mouse.wheel(0, 120)
            wizard.get_by_text("90%", exact=True).wait_for()
            click("Reset reporting zoom")
            wizard.get_by_text("100%", exact=True).wait_for()
            page.once("dialog", lambda dialog: dialog.accept())
            click("Cancel")
            page.evaluate("""async () => {
                const {list} = await import('/static/team-launch.js');
                const root = document.createElement('div');
                const teams = {Alpha: {members: {Jim: {}}}, Beta: {members: {Lee: {}}}};
                root.innerHTML = list({standalone: true, saved: Object.keys(teams),
                    directory: {teams, agents: {Jim: {}, Lee: {}}}, activeTeam: 'Beta', activeTeams: ['Beta']});
                if (!root.querySelector('[aria-label="Deploy Alpha"]') ||
                    root.querySelector('[aria-label="Deploy Beta"]')) throw Error('Incorrect deployment controls');
            }""")
            page.once("dialog", lambda dialog: dialog.accept("Renamed"))
            click("Rename Alpha")
            page.locator("[data-chat-first]").uncheck()
            with page.expect_response("**/api/teams/deploy") as response:
                click("Deploy Renamed")
            assert response.value.ok, response.value.text()
            assert not page.locator("dialog.projects").count()
            page.once("dialog", lambda dialog: dialog.dismiss())
            click("Delete Renamed")
            page.once("dialog", lambda dialog: dialog.accept())
            click("Delete Renamed")
            page.get_by_role("button", name="Deploy Renamed").wait_for(state="detached")
            assert not errors, errors
            page.evaluate("""async () => {
                const {initialState, draftData, draftKey} = await import('/static/team-model.js');
                const state = initialState({directory:{agents:{},teams:{}}}, {}, null, true);
                localStorage.setItem(draftKey, JSON.stringify(draftData(state)));
            }""")
            page.reload()
            click("Resume draft")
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
            page.get_by_role("button", name="Resume draft").wait_for()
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
                    const probe = document.createElement('span');
                    probe.style.color = 'var(--ui-edge)';
                    group.append(probe);
                    const edge = getComputedStyle(probe).color;
                    probe.remove();
                    return group.querySelectorAll('[data-group-member]').length === 2 &&
                        style.borderStyle === 'solid' && style.borderColor === edge &&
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
        for relative in ("scripts/wrapper.py", "aichat/wrappers/managed.py", "aichat/common/pty_bridge.py",
                         ".venv/Scripts/python.exe"):
            path = root.parent / "aiChat" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        TeamStore(root).save(directory(), "new")
        sock.bind(("127.0.0.1", 0))
        with (
            patch("backend.team_builder.desktop_executable", return_value="host.exe"),
            patch("backend.team_builder.open_desktop") as launch,
            patch("backend.api.team_routes.discover", return_value={"codex": True, "claude": True, "agy": True}),
            patch("backend.team_profiles.providers", return_value={"codex": True}),
            patch.dict(os.environ, DTU_BUILDER_LAUNCHER="DTU.exe"),
            patch("backend.team_builder.start_deployment") as deploy,
            patch("backend.control.start") as service,
        ):
            launch.side_effect = lambda exe, port, builder: Browser(f"http://127.0.0.1:{port}/", root / "logs/builder/profile")
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(serve_builder(root, sock))
            launch.assert_called_once_with("host.exe", ANY, builder=True)
            service.assert_not_called()
            deploy.assert_called_once()
            command, _, env = deploy.call_args.args
            assert env["DTU_DEPLOY_PROJECT"] == "null"
            assert command == ["DTU.exe", "--deploy", "Renamed"]
            assert env["DTU_CHAT_FIRST"] == "0"
            profiles = list((root.parent / "profiles").glob("Renamed */TermGrid/start.jsonc"))
            assert len(profiles) == 1 and ".deleted_" in profiles[0].parents[1].name


class Browser:
    def __init__(self, url, profile):
        self.url = url
        self.profile = profile

    def wait(self):
        exercise(self.url, self.profile)


if __name__ == "__main__":
    main()
