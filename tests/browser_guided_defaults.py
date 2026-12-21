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
        const shell = settingsShell({mount:document.body});
        shell.update([{id:'builder', name:'Team Builder', builder:true, type:'web'}]);
        shell.show('app:builder');
        window.startGuide = () => {
            const state = initialState({directory:{teams:{}, agents:{}},
                efforts:{claude:[], codex:[], agy:[]}}, {claude:true, codex:true}, null, true);
            beginSetup(state);
            const dialog = document.createElement('section');
            document.querySelector('main').replaceChildren(dialog);
            const render = () => { dialog.innerHTML = draw(); };
            const draw = setupController({state}, {dialog, render, problem:message => {throw Error(message)}});
            render();
        };
    }""")
    page.locator('[data-preference="type"]').select_option("1")
    page.locator('[data-preference="size"]').fill("7")
    page.locator('[data-preference="provider"]').select_option("codex")
    page.locator('[data-section="providers"]').click()
    model = page.locator('[data-preference="model.codex"]')
    model.fill("example-model")
    model.blur()
    page.evaluate("startGuide()")
    expect(page.get_by_label("Team name")).to_have_value("Marketing team")
    advance = page.locator('[data-op="next"]')
    advance.click()
    page.locator('[data-bind="purpose"]').fill("Plan a campaign")
    advance.click()
    expect(page.locator('[data-bind="size"]')).to_have_value("7")
    advance.click()
    expect(page.locator(".hire")).to_have_count(7)
    for hire in page.locator(".hire").all():
        expect(hire.locator('[data-bind="ai"]')).to_have_value("codex")
        expect(hire.locator('[data-bind="model"]')).to_have_value("example-model")
    page.locator('[data-bind="model"]').first.fill("manual")
    model.fill("updated-model")
    model.blur()
    page.locator('[data-op="back"]').click()
    page.locator('[data-bind="size"]').fill("8")
    advance.click()
    expect(page.locator('[data-bind="model"]').first).to_have_value("manual")
    expect(page.locator('[data-bind="model"]').nth(6)).to_have_value("example-model")
    expect(page.locator('[data-bind="model"]').nth(7)).to_have_value("updated-model")


if __name__ == "__main__":
    with serve_browser_files(Path(__file__).resolve().parents[1]) as url, sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        check(browser.new_page(), url)
        browser.close()
