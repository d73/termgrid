"""Session-only workspace restoration, without running a team."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


def check(page, url):
    page.set_default_timeout(4000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.add_init_script("""
      if (window === top) {
        const workspaces = ['Home','Team Builder','Leaders','Workers','Chat'].map(name =>
          ({id:name.replace(' ',''), name, host:'webview2', layout:{}}));
        Object.assign(workspaces[1],{type:'web',url:'termgrid://team-builder'});
        Object.assign(workspaces[4],{type:'web',url:'termgrid://aichat'});
        localStorage.setItem('termgrid-mock-settings', JSON.stringify({workspaces,activeWorkspaceId:'Home'}));
        if (location.hash) {
          window.chrome ??= {};
          window.chrome.webview = {
            addEventListener(_,fn){window.deliver=data=>fn({data})},
            postMessage(msg){window.lastMessage=msg}
          };
        }
      }
    """)
    page.goto(url)
    picker = page.get_by_label('Restore workspace', exact=True)
    ok = page.locator('.restore-workspace button')

    def advanced():
        page.locator('[data-action=settings]').click()
        page.locator('nav [data-section=advanced]').click()

    def close(name):
        tab = page.locator('.tab-label').get_by_text(name, exact=True)
        tab.click()
        tab.click()
        page.locator('.tabs').get_by_label('Close tab', exact=True).click()
        if page.locator('.dialog[open]').count():
            page.locator('.dialog[open] button[value=confirm]').click()
        expect(tab).to_have_count(0)

    advanced()
    expect(picker).to_be_disabled()
    expect(ok).to_be_disabled()
    page.keyboard.press('Escape')
    close('Workers')
    close('Leaders')
    close('Team Builder')
    for name in ['Workers','Team Builder','Leaders']:
        advanced()
        picker.select_option(label=name)
        ok.click()
        expect(page.locator('.tab[aria-selected=true] .tab-label')).to_have_text(name)
    expect(page.locator('.tab-label')).to_have_text(['Home','Team Builder','Leaders','Workers','Chat'])
    advanced()
    expect(ok).to_be_disabled()
    page.goto(url + '&native=1#desktop=Home')
    page.wait_for_function("window.lastMessage?.action==='ready'")
    page.evaluate("deliver({order:['Home','Workers'],detached:[],closed:['TeamBuilder','Leaders','Chat']})")
    advanced()
    expect(picker.locator('option')).to_have_text(['Team Builder','Leaders'])
    picker.select_option('Leaders')
    ok.click()
    assert page.evaluate('lastMessage') == {'action':'restoreWorkspace','target':'Leaders'}
    page.evaluate("deliver({order:['Home','Leaders','Workers'],detached:[],closed:['TeamBuilder','Chat']})")
    advanced()
    expect(picker.locator('option')).to_have_text(['Team Builder'])
    page.evaluate("deliver({order:['Home','TeamBuilder','Leaders','Workers'],detached:[],closed:['Chat']})")
    expect(ok).to_be_disabled()
    assert not errors, errors


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                check(browser.new_page(), f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1')
                browser.close()
        finally:
            server.shutdown()
    print('PASS: session restore, order, focus, eligibility and desktop messages')
