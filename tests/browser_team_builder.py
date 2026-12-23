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
from backend.team_profiles import offline_layout, profile_files, publish_instructions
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
    # A legacy draft opens the roster editor directly. New teams use the guide below.
    legacy_draft = """async () => {
        const {initialState, draftData, draftKey} = await import('/static/team-model.js');
        const state = initialState({directory:{agents:{},teams:{}}}, {}, null, false);
        localStorage.setItem(draftKey, JSON.stringify(draftData(state)));
    }"""
    page.evaluate(legacy_draft)
    click("Team Builder")
    click("Resume draft")
    assert page.get_by_label("Model 1").input_value() == ""
    assert page.locator('[data-field="model"] option:checked').first.inner_text() == "Default (configured-codex)"
    assert page.get_by_label("AI 1", exact=True).locator("option").all_text_contents() == ["Agy", "Claude", "Codex"]
    assert page.get_by_label("Effort 1").input_value() == ""
    assert page.locator('[data-field="effort"] option:checked').first.inner_text() == "Default (high)"
    page.get_by_label("AI 1", exact=True).select_option("agy")
    assert page.get_by_label("Model 1").locator("option").all_text_contents() == [
        "Default (Gemini Example)", "gemini-test", "Gemini Example"
    ]
    assert page.get_by_label("Effort 1").is_disabled()
    page.get_by_label("AI 1", exact=True).select_option("codex")
    page.get_by_label("Name 1", exact=True).evaluate("""el => {
        const data = new DataTransfer();
        data.setData('text/plain','Jo\\tClaude\\tfixture\\thigh\\tLead\\nPat\\tCodex\\t\\t\\tBuilder');
        el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data, bubbles:true, cancelable:true}));
    }""")
    assert page.get_by_label("Name 2", exact=True).input_value() == "Pat"
    assert page.locator('#team-titles option[value="Builder"]').count() == 1
    title = page.get_by_label("Job title 2", exact=True)
    title.fill("  QA_Lead  ")
    page.get_by_label("Job title 1", exact=True).focus()
    assert page.locator('#team-titles option[value="QA_Lead"]').count() == 1
    title.fill("Worker1")
    title.press("Tab")
    assert not page.locator('#team-titles option[value="Worker1"]').count()
    click("Duplicate member 1")
    assert page.get_by_label("Name 3", exact=True).input_value() == ""
    assert page.get_by_label("Model 3").input_value() == "fixture"
    assert page.get_by_label("Job title 3").input_value() == "Lead"
    page.once("dialog", lambda dialog: dialog.accept())
    click("Use Trio preset")
    page.get_by_label("Model 3").select_option("gpt-6.3-astra")
    page.get_by_label("Effort 3").select_option("medium")
    click("Save draft")
    page.reload()
    click("Team Builder")
    click("Resume draft")
    assert page.locator('#team-titles option[value="QA_Lead"]').count() == 1
    assert page.locator('#team-titles option[value="Builder"]').count() == 1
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
    assert "project" not in page.locator(".team-wizard").inner_text().lower()
    team = TeamStore(root).snapshot()["directory"]["teams"]["Trio"]
    assert team["order"] == ["Codex", "Agy", "Claude"]
    assert team["members"]["Claude"]["reportsTo"] == "Codex"
    click("Launch team")
    page.get_by_text("Install or add these CLIs", exact=False).wait_for()
    assert not (root.parent / "Temp").exists()
    click("Done")
    page.get_by_text("Trio", exact=True).wait_for()
    click("Create team")
    page.get_by_label("Team name").fill("Second")
    page.get_by_label("Team name").press("Enter")
    capture("meeting-space")
    page.get_by_label("Collaboration space name").fill("Review room")
    advance = page.locator('[data-op=next]')
    advance.click()
    advance.click()
    page.locator('[data-bind=purpose]').fill("Review new work")
    advance.click()
    page.locator('[data-bind=size]').fill("1")
    advance.click()
    page.get_by_role("checkbox", name="Agy").uncheck()
    advance.click()
    page.locator('[data-bind=name]').fill("claude")
    page.locator('[data-bind=role]').fill("Lead")
    advance.click()
    page.get_by_text("Claude belongs to Trio.", exact=False).wait_for()
    page.locator('[data-bind=name]').fill("Taylor")
    advance.click()
    advance.click()
    page.locator('[data-op=assist][data-index="0"]').click()
    assert page.get_by_label("Draft provider").locator("option").all_text_contents() == ["Claude", "Codex"]
    click("Discard")
    page.locator('[data-bind=work]').fill("Coordinate the review")
    advance.click()
    click("Save team")
    page.get_by_role("heading", name="Second is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["teams"]["Second"]["meetingSpace"] == "Review room"
    assert TeamStore(root).snapshot()["directory"]["teams"]["Trio"] == team
    click("Done")
    page.get_by_role("heading", name="Saved teams").wait_for()
    capture("saved")
    click("Edit Second")
    page.locator('nav [data-index="3"]').click()
    click("Save team")
    page.get_by_role("heading", name="Second is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["teams"]["Second"]["meetingSpace"] == "Review room"
    click("Done")
    page.get_by_role("heading", name="Saved teams").wait_for()
    assert "project" not in page.locator(".team-wizard").inner_text().lower()
    click("Edit Trio")
    page.locator('nav [data-index="3"]').click()
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["teams"]["Trio"] == team
    click("Done")
    click("Edit Trio")
    click("Next →")
    page.get_by_label("Reporting structure").select_option("-2")
    page.locator('[data-drop="1"]').drag_to(page.locator('[data-drop="0"]'))
    assert page.get_by_label("Manager of Agy").input_value() == "0"
    click("Undo")
    page.get_by_label("Manager of Agy").select_option("0")
    capture("custom")
    page.get_by_label("Select Claude", exact=True).check()
    page.get_by_label("Select Agy", exact=True).check()
    page.once("dialog", lambda dialog: dialog.accept("Quality"))
    click("Group selected (2)")
    capture("group")
    click("Undo")
    assert page.get_by_label("Manager of Agy").input_value() == "0"
    click("Next →")
    click("Claude")
    page.get_by_label("Instructions", exact=True).fill("Private unsaved change.")
    click("Draft with AI")
    page.get_by_label("Draft provider").select_option("agy")
    assert page.get_by_label("Draft effort").is_disabled()
    assert "claude-other" not in page.get_by_label("Draft model").inner_text()
    page.get_by_label("Draft provider").select_option("codex")
    page.get_by_label("Draft model").select_option("gpt-6.3-astra")
    page.get_by_label("Draft effort").select_option("medium")
    page.get_by_label("Guidance").fill("Keep reviews short. Mention escalation.")
    click("Review prompt")
    page.get_by_text("Prompt for Codex").wait_for()
    page.get_by_text("Codex · gpt-6.3-astra · medium", exact=True).wait_for()
    prompt = page.locator(".writing pre").inner_text()
    assert "Check the patch before handoff." in prompt and "savedAgreement" in prompt
    assert "Private unsaved change." not in prompt
    capture("prompt")
    click("Send to Codex")
    page.get_by_text("Suggested", exact=True).wait_for()
    capture("compare")
    click("Discard")
    assert page.get_by_label("Instructions", exact=True).input_value() == "Private unsaved change."
    page.get_by_label("Instructions", exact=True).fill("Check the patch before handoff.")
    click("Approve & continue →")
    seats.first.drag_to(seats.nth(1))
    seats.first.get_by_text("Agy", exact=True).first.wait_for()
    click("Undo")
    seats.first.click()
    page.get_by_label("Workspace", exact=True).fill("Planning")
    click("Apply")
    page.locator(".hint b").get_by_text("Planning").wait_for()
    capture("workspaces")
    page.once("dialog", lambda dialog: dialog.accept())
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    edited = TeamStore(root).snapshot()["directory"]["teams"]["Trio"]
    assert edited["positions"]["Codex"]["workspace"] == "Planning"
    assert edited["members"]["Agy"]["reportsTo"] == "Claude"
    assert edited["members"]["Claude"]["instructions"] == "Check the patch before handoff."
    click("Done")
    click("Edit Trio")
    page.once("dialog", lambda dialog: dialog.accept())
    click("Remove member 2")
    page.locator('nav [data-index="3"]').click()
    page.once("dialog", lambda dialog: dialog.accept())
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    click("Done")
    click("Edit Second")
    click("＋ Add agent")
    page.get_by_label("Name 2", exact=True).fill("AGY")
    page.get_by_label("Job title 2").fill("Artist")
    click("Next →")
    page.get_by_text("Agy is reserved.", exact=False).wait_for()
    page.once("dialog", lambda dialog: dialog.accept())
    click("Cancel")
    for source in ("4-Grandmasters", "5-Gods"):
        page.evaluate(legacy_draft)
        click("Refresh")
        click("Resume draft")
        click("Import layout")
        page.get_by_label("Source layout").select_option(source + "/start.jsonc")
        page.get_by_label("New name for a1", exact=True).wait_for()
        page.get_by_text("Imported Codex leaders", exact=False).wait_for()
        if source == "4-Grandmasters":
            capture("import")
        else:
            assert page.get_by_role("button", name="Continue to members →").is_disabled()
            page.get_by_label("Prefix for taken names").fill("Gods-")
            capture("collisions")
            click("Preview names")
            assert page.get_by_label("New name for a1", exact=True).input_value() == "Gods-a1"
        click("Continue to members →")
        if source == "4-Grandmasters":
            page.get_by_label("Name 1", exact=True).fill("EditedLead")
            page.get_by_label("AI 1", exact=True).select_option("codex")
            page.get_by_label("Model 1", exact=True).select_option("fixture-edited")
            page.get_by_label("Effort 1", exact=True).select_option("high")
            page.get_by_label("Job title 1", exact=True).fill("Reviewer")
        click("Next →")
        click("Next →")
        click("Approve & continue →")
        click("Save team")
        page.get_by_role("heading", name=source + " is ready").wait_for()
        click("Done")
    saved = TeamStore(root).snapshot()["directory"]["teams"]
    agent = TeamStore(root).snapshot()["directory"]["agents"]["EditedLead"]
    assert agent == {"ai": "codex", "model": "fixture-edited", "effort": "high"}
    assert saved["4-Grandmasters"]["members"]["EditedLead"]["jobTitle"] == "Reviewer"
    assert "a1" in saved["4-Grandmasters"]["members"]
    assert "Gods-a1" in saved["5-Gods"]["members"]
    click("Refresh")
    click("Edit 5-Gods")
    page.locator('nav [data-index="3"]').click()
    click("Save team")
    page.get_by_role("heading", name="5-Gods is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["teams"] == saved
    click("Done")
    click("Edit Trio")
    page.get_by_label("Availability of Claude").select_option("on_leave")
    assert page.locator(".edit-roster td").evaluate_all(
        "cells => cells.every(td => td.scrollWidth <= td.clientWidth + 1)")
    capture("availability")
    page.locator('nav [data-index="3"]').click()
    page.locator(".absent").get_by_text("On leave · Seat reserved").wait_for()
    capture("reserved")
    page.once("dialog", lambda dialog: dialog.accept())
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    assert TeamStore(root).snapshot()["directory"]["agents"]["Claude"]["status"] == "on_leave"
    click("Done")
    click("Edit Trio")
    page.get_by_label("Availability of Claude").select_option("active")
    page.locator('nav [data-index="3"]').click()
    page.once("dialog", lambda dialog: dialog.accept())
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    click("Done")
    active = {"activeTeam": "Trio", "recoveryRequired": False}
    reviewed = {"outgoing": "Trio", "incoming": "Second", "sessions": {"panes": [
        {"name": "Claude", "status": "running"}, {"name": "Codex", "status": "busy"}]}}
    with (patch.object(TeamStore, "activation", return_value=active),
          patch("backend.api.team_routes.transition", return_value=reviewed) as change):
        click("Refresh")
        click("Edit Trio")
        page.locator('nav [data-index="3"]').click()
        click("Save team")
        page.get_by_role("heading", name="Trio saved").wait_for()
        capture("active-saved")
        click("Stop team")
        page.locator(".shutdown .primary").wait_for()
        click("Cancel")
        click("Done")
        page.get_by_role("button", name="Switch team").first.click()
        page.get_by_role("button", name="Stop and switch").wait_for()
        capture("switch")
        click("Wait and recheck")
        page.get_by_role("button", name="Stop and switch", disabled=False).wait_for()
        click("Cancel")
        click("Stop team")
        page.locator(".shutdown .primary").wait_for()
        capture("stop")
        click("Cancel")
        assert all(call.kwargs["confirm"] is None for call in change.call_args_list)
        click("Agents")
        assert page.get_by_role("button", name="Retire Codex").is_disabled()
        click("Close")
    assert not (root.parent / "Temp").exists()
    click("Done")
    store = TeamStore(root)
    files = profile_files(store.snapshot()["directory"], "Trio")
    layout = offline_layout(store, store.profile_folder("Trio"), files)
    publish_instructions(store, layout, "Trio")
    click("Refresh")
    click("Agents")
    capture("agents")
    click("Retire Codex")
    confirm = page.get_by_role("button", name="Retire permanently")
    confirm.wait_for()
    capture("retire")
    field = page.locator('.retirement [type=text]')
    field.fill("codex")
    assert confirm.is_disabled()
    field.fill("Codex")
    cleanup = page.locator('.retirement [type=checkbox]')
    assert not cleanup.is_checked()
    cleanup.check()
    confirm.click()
    page.get_by_text("Codex retired", exact=True).wait_for()
    assert not (root.parent / "Temp/Codex").exists()
    click("Back to teams")
    page.get_by_text("1 member", exact=True).nth(1).wait_for()
    click("Agents")
    page.get_by_text("Codex (Retired)", exact=False).first.click()
    capture("history")
    assert "Codex" not in store.snapshot()["directory"]["agents"]
    click("Close")
    click("Edit Trio")
    page.get_by_label("Name 1", exact=True).fill("RenamedLead")
    click("＋ Add agent")
    page.get_by_label("Name 2", exact=True).fill("Codex")
    page.get_by_label("Job title 2").fill("Builder")
    page.locator('nav [data-index="3"]').click()
    page.once("dialog", lambda dialog: dialog.accept())
    click("Save team")
    page.get_by_role("heading", name="Trio is ready").wait_for()
    assert store.snapshot()["directory"]["agents"]["Codex"] == {"ai": "codex"}
    assert "RenamedLead" in store.snapshot()["directory"]["teams"]["Trio"]["members"]
    assert not (root.parent / "Temp/Codex").exists()


def check_desktop_tabs(page):
    # Each WebView2 document owns one workspace but draws the full tab strip.
    data = page.request.get(page.url + "api/bootstrap").json()
    spaces = [{"id": name, "name": name, "type": "web", "host": "webview2",
               "url": "https://example.org/" + name, "layout": {}} for name in ("Chat", "Dash")]
    data["settings"].update(workspaces=spaces, activeWorkspaceId="Chat")
    for active in ("Chat", "Dash", "Builder"):
        if active == "Builder":
            spaces.insert(1, {"id": active, "name": active, "type": "web", "host": "webview2",
                              "url": "termgrid://team-builder", "layout": {}})
        view = page.context.browser.new_page()
        view.set_default_timeout(5000)
        view.add_init_script("""window.chrome ??= {}; window.chrome.webview = {
          addEventListener() {}, postMessage(m) { if (m.action === 'ready') window.readyId = m.target; }
        };""")
        view.route("**/api/bootstrap", lambda r: r.fulfill(json=data))
        view.route("https://example.org/**", lambda r: r.fulfill(body="test"))
        view.goto(page.url + "#desktop=" + active)
        view.wait_for_function("id => window.readyId === id", arg=active)
        assert view.locator(".topbar .tab").all_text_contents() == [s["name"] for s in spaces]
        assert view.locator(".tabs [aria-selected=true]").inner_text() == active
        if active == "Builder":
            view.get_by_role("button", name="Create team", exact=True).click()
            view.get_by_label("Team name", exact=True).wait_for()
            assert view.locator(".web-workspace iframe").count() == 0
        else:
            assert view.locator("#team-panel").is_hidden()
            assert view.locator(".web-workspace iframe").count() == 1
        view.close()


def exercise_tab(page, root):
    check_desktop_tabs(page)
    page.set_default_timeout(4500)
    tab = page.locator(".tabs").get_by_role("button", name="Team Builder", exact=True)
    tab.click()
    page.get_by_role("button", name="Create team", exact=True).click()
    name = page.get_by_label("Team name", exact=True)
    name.fill("Retained team")
    assert not page.locator("dialog:modal").count()
    assert page.locator(".tabs [aria-selected=true] .tab-label").inner_text() == "Team Builder"
    page.locator(".tabs .tab-label").first.click()
    assert not name.is_visible()
    assert page.locator(".tabs [aria-selected=true]").count()==1
    tab.click()
    assert name.input_value()=="Retained team"
    tab.press("Alt+Shift+ArrowLeft")
    assert page.locator(".tabs .tab-label").all_text_contents() == ["Team Builder", "Workspace"]
    assert name.input_value() == "Retained team"
    page.on("dialog",lambda dialog:dialog.accept())
    page.evaluate("document.activeElement.blur()")
    assert page.evaluate("document.activeElement === document.body")
    page.keyboard.press("Escape")
    assert not page.get_by_role("button", name="Open Team Builder").count()
    page.get_by_role("button", name="Create team", exact=True).click()
    name.fill("Review")
    name.press("Enter")
    page.get_by_label("Collaboration space name").fill("Clubhouse")
    page.locator('[data-op=next]').click()
    page.locator('[data-op=next]').click()
    page.locator('[data-op=assist]').click()
    page.get_by_text('Review prompt',exact=True).click()
    page.get_by_text('Send to Codex',exact=True).click()
    page.get_by_text('Use suggestion',exact=True).click()
    assert page.locator('[data-bind=purpose]').input_value().startswith('Review each change')
    page.set_viewport_size({"width":390,"height":800})
    assert page.locator(".team-wizard").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.set_viewport_size({"width": 1250, "height": 850})
    tab.click()
    page.locator(".tabs").get_by_role("button", name="Close tab", exact=True).click()
    page.locator(".dialog").get_by_role("button", name="Close tab", exact=True).click()
    page.locator("#team-panel").wait_for(state="hidden")
    assert page.locator(".tabs .tab-label").all_text_contents() == ["Workspace"]


def exercise_samples(page, root):
    page.set_default_timeout(5000)
    page.get_by_role("button", name="Team Builder", exact=True).click()
    page.get_by_role("button", name="Create team", exact=True).click()
    page.get_by_label("Team name").fill("Studio")
    page.get_by_label("Team name").press("Enter")
    page.get_by_label("Collaboration space name").fill("Review room")
    advance = page.locator('[data-op=next]')
    advance.click()
    agreement = page.locator('[data-bind=agreement]')
    work = page.locator('[data-bind=work]')
    for index in (1, 2, 0):
        page.locator(f'[data-op=type][data-index="{index}"]').click()
        advance.click()
        page.locator('[data-bind=purpose]').fill("Launch our new app")
        advance.click()
        page.locator('[data-bind=size]').fill("1")
        advance.click()
        page.get_by_role("checkbox", name="Agy").uncheck()
        advance.click()
        page.locator('[data-bind=name]').wait_for()
        advance.click()
        page.locator('[data-op=suggest]').wait_for()
        advance.click()
        agreement.wait_for()
        for i, count, field in [(-1, 2, agreement), (0, 8, work)]:
            picker = page.locator(f'[data-sample="{i}"]')
            choices = picker.locator("option").all_text_contents()[1:-1]
            assert len(choices) == count
            contents = set()
            for choice in choices:
                field.fill("")
                picker.select_option(label=choice)
                page.wait_for_function("el => el.value.length > 100", arg=field.element_handle())
                contents.add(field.input_value())
            assert len(contents) == count
            page.once("dialog", lambda dialog: dialog.dismiss())
            picker.select_option(label=choices[0])
            assert field.input_value() in contents
            field.fill("")
            picker.select_option(label=choices[0])
            page.wait_for_function("el => el.value.length > 100", arg=field.element_handle())
        if index:
            work.fill("")
            page.locator('[data-op=go][data-index="1"]').click()
    if output := os.environ.get("TERMGRID_TEAM_SCREENSHOTS"):
        page.locator(".team-wizard").evaluate("el => el.scrollTop=100")
        page.screenshot(path=Path(output) / "samples.png")
    page.set_viewport_size({"width":390,"height":800})
    assert page.locator(".team-wizard").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.set_viewport_size({"width":1250,"height":850})
    page.locator('[data-op=assist][data-index="-1"]').click()
    assert agreement.input_value() in page.get_by_label("Guidance").input_value()
    page.get_by_text("Discard", exact=True).click()
    work.fill("Check the release notes")
    page.locator('[data-op=assist][data-index="0"]').click()
    assert work.input_value() in page.get_by_label("Guidance").input_value()
    page.get_by_text("Review prompt", exact=True).click()
    page.get_by_text("Send to Codex", exact=True).click()
    page.get_by_text("Use suggestion", exact=True).click()
    advance.click()
    advance.click()
    page.get_by_role("heading", name="Studio is ready").wait_for()
    team = TeamStore(root).snapshot()["directory"]["teams"]["Studio"]
    assert "Before coding" in team["agreement"]
    assert team["members"]["Avery"]["instructions"].startswith("Review each change")


def exercise_rename(page, root):
    from backend.team_activation import validate_profile
    from backend.team_operations import create_team
    from backend.team_profiles import CompiledTeamProfile

    store = TeamStore(root)
    team = {"members": {"b1": {"jobTitle": "Lead"}, "b2": {"jobTitle": "Dev", "reportsTo": "b1"}}}
    directory = {"version": 1, "teams": {"Alpha": team}, "agents": {k: {"ai": "codex"} for k in team["members"]}}
    create_team(store, directory, "Alpha", "new")
    page.set_default_timeout(5000)

    def click(name):
        page.get_by_role("button", name=name, exact=True).click()

    page.reload()
    click("Team Builder")
    click("Edit Alpha")
    page.get_by_label("Name 1", exact=True).fill("a6")
    page.get_by_label("Name 2", exact=True).fill("a7")
    page.locator('nav [data-index="3"]').click()
    reviews = []

    def approve(dialog):
        reviews.append(dialog.message)
        dialog.accept()

    page.once("dialog", approve)
    click("Save team")
    page.get_by_role("heading", name="Alpha is ready").wait_for()
    assert "b1 → a6" in reviews[0] and "b2 → a7" in reviews[0]
    click("Done")
    click("Edit Alpha")
    assert page.get_by_label("Name 1", exact=True).input_value() == "a6"
    saved = store.snapshot()["directory"]
    assert set(saved["agents"]) == {"a6", "a7"}
    assert saved["teams"]["Alpha"]["members"]["a7"]["reportsTo"] == "a6"
    profile = CompiledTeamProfile(saved, "Alpha")
    folder = store.profile_folder("Alpha")
    profile.verify(store, folder)
    assert validate_profile(root, offline_layout(store, folder, profile.files)) == "Alpha"


def main(scenario=exercise):
    with TemporaryDirectory(dir=TEMP) as tmp, socket.socket() as sock:
        root = Path(tmp).resolve() / "TermGrid"
        config = root / "config"
        shutil.copytree(ROOT / "tests/fixtures/onboarding", config)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        (config / "default.jsonc").write_text(
            '{"profile":"default","workspaces":[{"workspace":"Workspace","panes":[]},'
            '{"workspace":"Team Builder","type":"web","url":"termgrid://team-builder"}]}', encoding="utf-8")
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = create_app()
        app.state.termgrid.port = port
        app.state.termgrid.selected_layout = LayoutRuntime(config / "default.jsonc", root)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", loop="asyncio:SelectorEventLoop"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        with (patch("backend.api.team_routes.draft", return_value={
                  "text": "Review each change for regressions. "
                          "Give Agy a short list of fixes. Escalate blockers to Codex before handoff."}) as draft,
              patch("backend.api.team_routes.discover", return_value={
                  "codex": True, "agy": True, "claude": False,
                  "defaults": {"codex": {"model": "configured-codex", "effort": "high"},
                               "agy": {"model": "Gemini Example", "effort": "medium"}},
                  "catalog": {"codex": {"models": ["fixture-edited", "gpt-6.3-astra"]},
                              "agy": {"models": ["claude-other", "gemini-test"]},
                              "claude": {"acp": True, "models": ["fixture"]}},
              }),
              patch("backend.team_profiles.providers", return_value={}),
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
                        scenario(page, root)
                        if scenario is exercise_rename:
                            draft.assert_not_called()
                        else:
                            draft.assert_called_once()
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
    import sys
    main(exercise_rename if "--rename" in sys.argv else
         exercise_samples if "--samples" in sys.argv else exercise_tab if "--tab" in sys.argv else exercise)
