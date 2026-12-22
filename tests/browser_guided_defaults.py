"""Exercise shared Settings through guided Team Builder without saving a team."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.browser_fixture import serve_browser_files


def check(page, url):
    page.set_default_timeout(2500)
    page.route("**/fixture", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
    page.goto(url + "/fixture")
    page.evaluate("""async () => {
        const {settingsShell} = await import('/static/suite/settings.js');
        const {beginSetup, setupController} = await import('/static/team-setup.js');
        const {initialState} = await import('/static/team-model.js');
        const {providerPreferences} = await import('/static/team-choices.js');
        const shell = settingsShell({mount:document.body, builderSettings:providerPreferences(async () => ({
            efforts:{codex:['medium','high'], agy:[]},
            catalog:{codex:{models:['example-model','updated-model']},agy:{models:['claude-other','gemini-test']}}
        }))});
        shell.update([{id:'builder', name:'Team Builder', builder:true, type:'web'}]);
        shell.show('app:builder');
        window.startGuide = () => {
            const state = initialState({directory:{teams:{}, agents:{}},
                efforts:{claude:[], codex:['medium','high'], agy:[]}}, {claude:false, codex:true,
                defaults:{agy:{model:'claude-other'}}, catalog:{
                    codex:{models:['manual','gpt-6.2','gpt-6.10','gpt-6.3']},
                    agy:{models:['claude-other','gemini-example']},
                    claude:{acp:true, models:['alternate','claude-a-4-5','claude-b-5-1-20260601','claude-b-5-1-20260801']}}}, null, true);
            beginSetup(state);
            const dialog = document.createElement('section');
            document.querySelector('main').replaceChildren(dialog);
            const render = () => { dialog.innerHTML = draw(); };
            const draw = setupController({state}, {dialog, render, request:async () => state.detected, problem:message => {throw Error(message)}});
            render();
        };
    }""")
    page.locator('[data-preference="type"]').select_option("1")
    page.locator('[data-preference="size"]').fill("7")
    page.locator('[data-preference="provider"]').select_option("codex")
    page.locator('[data-section="providers"]').click()
    model = page.locator('[data-preference="model.codex"]')
    model.select_option("example-model")
    model.blur()
    page.locator('[data-preference="effort.codex"]').select_option("high")
    expect(page.locator('[data-preference="effort.agy"]')).to_be_disabled()
    expect(page.locator('[data-preference="model.agy"] option:enabled')).to_have_text(["gemini-test"])
    page.evaluate("startGuide()")
    heading = page.locator("#team-heading")
    expect(heading).to_have_text("What's the name of your team?")
    name = page.get_by_label("Team name", exact=True)
    expect(name).to_have_value("")
    meeting = page.get_by_label("Collaboration space name", exact=True)
    expect(meeting).to_have_count(0)
    name.fill("  R&D <West>  ")
    advance = page.locator('[data-op="next"]')
    advance.click()
    expect(page.locator(".phase")).to_have_text("Step 1 of 9")
    expect(meeting).to_be_focused()
    expect(advance).to_be_disabled()
    meeting.fill("   ")
    expect(advance).to_be_disabled()
    meeting.fill("${APP}")
    expect(advance).to_be_disabled()
    meeting.fill("bad\u200bname")
    expect(advance).to_be_disabled()
    meeting.fill("  R&D <Room>  ")
    name.fill("")
    expect(advance).to_be_disabled()
    name.fill("R&D <West>")
    meeting.press("Enter")
    expect(page.locator(".phase")).to_have_text("Step 2 of 9")
    expect(heading).to_have_text("What kind of team will R&D <West> be?")
    expect(page.locator('[data-op=type][aria-pressed=true] strong')).to_have_text("Marketing")
    page.locator('[data-op=back]').click()
    expect(name).to_have_value("R&D <West>")
    expect(meeting).to_have_value("R&D <Room>")
    name.fill("Launch")
    advance.click()
    expect(heading).to_have_text("What kind of team will Launch be?")
    advance.click()
    page.locator('[data-bind="purpose"]').fill("Plan a campaign")
    advance.click()
    expect(page.locator('[data-bind="size"]')).to_have_value("7")
    advance.click()
    expect(page.locator(".phase")).to_have_text("Step 5 of 9")
    expect(page.locator(".ai-choice")).to_have_text(["Agy", "Claude", "Codex"])
    claude = page.get_by_role("checkbox", name="Claude")
    codex = page.get_by_role("checkbox", name="Codex")
    expect(claude).to_be_checked()
    expect(codex).to_be_checked()
    agy = page.get_by_role("checkbox", name="Agy")
    agy.uncheck()
    claude.uncheck()
    codex.uncheck()
    expect(advance).to_be_disabled()
    codex.check()
    advance.click()
    expect(page.locator(".phase")).to_have_text("Step 6 of 9")
    expect(page.locator('[data-bind="ai"]').first.locator('option')).to_have_count(1)
    expect(page.locator(".hire")).to_have_count(7)
    expect(page.locator('select[data-bind="model"]').first.locator("option")).to_have_text([
        "CLI default", "gpt-6.10", "gpt-6.3", "gpt-6.2", "manual", "example-model"
    ])
    for hire in page.locator(".hire").all():
        expect(hire.locator('[data-bind="effort"]')).to_have_value("high")
        expect(hire.locator('[data-bind="ai"]')).to_have_value("codex")
        expect(hire.locator('[data-bind="model"]')).to_have_value("example-model")
    page.locator('[data-bind="model"]').first.select_option("manual")
    model.select_option("updated-model")
    model.blur()
    page.locator('[data-op="back"]').click()
    expect(claude).not_to_be_checked()
    claude.check()
    page.locator('[data-op="back"]').click()
    page.locator('[data-bind="size"]').fill("8")
    advance.click()
    advance.click()
    expect(page.locator('[data-bind="model"]').first).to_have_value("manual")
    expect(page.locator('[data-bind="model"]').nth(6)).to_have_value("example-model")
    expect(page.locator('[data-bind="model"]').nth(7)).to_have_value("updated-model")
    expect(page.locator('select[data-bind="ai"]').first.locator("option")).to_have_text(["Claude", "Codex"])
    page.on("dialog", lambda dialog: dialog.accept())
    page.locator('[data-bind="ai"]').first.select_option("claude")
    models = page.locator('select[data-bind="model"]').first
    expect(models).to_have_value("")
    expect(models.locator("option")).to_have_text([
        "CLI default", "claude-b-5-1-20260801", "claude-b-5-1-20260601", "claude-a-4-5", "alternate"
    ])
    models.select_option("alternate")
    page.locator('[data-op="back"]').click()
    codex.uncheck()
    advance.click()
    expect(page.locator('select[data-bind="ai"] option[value=codex]')).to_have_count(0)
    expect(models).to_have_value("alternate")
    page.locator('[data-op="back"]').click()
    agy.check()
    advance.click()
    page.locator('[data-bind="ai"]').first.select_option("agy")
    expect(models.locator("option:enabled")).to_have_text(["gemini-example"])
    models.select_option("gemini-example")
    expect(models).to_have_value("gemini-example")


def check_chat_tab(page, url):
    page.route("**/fixture", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
    page.goto(url + "/fixture")
    page.evaluate("""async () => {
        const {createTabBar} = await import('/static/tabs.js');
        const {store} = await import('/static/workspace-store.js');
        store.state = {panes:[], settings:{workspaces:[
            {id:'chat', type:'web', url:'termgrid://aichat', name:'Clubhouse', layout:{}},
            {id:'main', name:'Main', layout:{}}
        ]}};
        window.saves = 0;
        createTabBar(document.querySelector('main'), {scheduleSave:()=>window.saves++}).updateTabs();
    }""")
    page.get_by_role("button", name="Rename workspace (F2)", exact=True).click()
    field = page.get_by_label("Tab name", exact=True)
    field.fill("${APP}")
    field.press("Enter")
    expect(field).to_be_focused()
    field.fill(" main ")
    field.press("Enter")
    expect(field).to_be_focused()
    field.press("Escape")
    tab = page.locator(".tab").first
    expect(tab).to_have_text("Clubhouse")
    tab.press("F2")
    field.fill("  Studio  ")
    field.press("Enter")
    expect(tab).to_have_text("Studio")
    assert page.evaluate("window.saves") == 1


if __name__ == "__main__":
    with serve_browser_files(Path(__file__).resolve().parents[1]) as url, sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        check(browser.new_page(), url)
        check_chat_tab(browser.new_page(), url)
        browser.close()
