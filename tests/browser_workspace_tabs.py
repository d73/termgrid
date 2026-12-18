"""Move real TermGrid pages between headless Chrome windows with isolated mock panes."""
import json
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://grid.test/static/index.html?mock=1&workspace='


def exercise(context):
    errors = []
    loads = []
    context.on('weberror', lambda error: errors.append(str(error.error)))

    def serve(route):
        path = route.request.url.partition('/static/')[2].split('?')[0]
        route.fulfill(path=ROOT / 'static' / path)

    def web(route):
        loads.append(route.request.url)
        route.fulfill(content_type='text/html', body='<textarea></textarea><input type=file>')

    context.route('https://grid.test/static/**', serve)
    context.route('https://web.test/**', web)
    worker = next(iter(context.service_workers), None) or context.wait_for_event('serviceworker')
    terminal = context.new_page()
    terminal.goto(BASE + 'team-a')
    terminal.wait_for_selector('.tile')
    terminal.evaluate("""() => {
      const settings = {theme:'system', workspaces:[
        {id:'team-a',name:'Team A',layout:{planner:{x:0,y:0,w:12,h:12}}},
        {id:'web',type:'web',name:'aiChat',url:'https://web.test/',layout:{}}
      ]};
      localStorage.setItem('termgrid-mock-settings', JSON.stringify(settings));
    }""")
    terminal.reload()
    terminal.wait_for_selector('.tile')
    terminal.evaluate("window.tile = document.querySelector('.tile')")
    page = context.new_page()
    page.goto(BASE + 'web')
    frame = page.frame_locator('iframe')
    frame.locator('textarea').fill('unsent')
    frame.locator('input').set_input_files(dict(name='file.txt', mimeType='text/plain', buffer=b'attachment'))
    assert page.title().startswith('aiChat')
    assert terminal.title().startswith('Team A')
    assert not page.locator('.tile').count()

    def verify():
        assert frame.locator('textarea').input_value() == 'unsent'
        assert frame.locator('input').evaluate('el => el.files[0].text()') == 'attachment'
        assert loads == ['https://web.test/']
        assert terminal.evaluate("window.tile === document.querySelector('.tile')")

    for current in (page, terminal):
        original = worker.evaluate("""async url => {
          self.target = (await chrome.tabs.query({})).find(t => t.url === url);
          return target.windowId;
        }""", current.url)
        detached = worker.evaluate('async () => (await chrome.windows.create({tabId:target.id})).id')
        assert detached != original
        verify()
        restored = worker.evaluate("""async () =>
          (await chrome.tabs.move(target.id,{windowId:target.windowId,index:-1})).windowId""")
        assert restored == original
        verify()

    terminal.bring_to_front()
    terminal.locator('.tab').first.press('F2')
    terminal.get_by_label('Tab name', exact=True).fill('Renamed')
    terminal.get_by_label('Tab name', exact=True).press('Enter')
    page.get_by_text('Renamed', exact=True).wait_for()
    verify()
    terminal.get_by_text('aiChat', exact=True).click()
    terminal.get_by_text('already open', exact=False).wait_for()
    page.close()
    terminal.bring_to_front()
    with context.expect_page() as opened:
        terminal.get_by_text('aiChat', exact=True).click()
    reopened = opened.value
    reopened.wait_for_selector('iframe')
    assert reopened.url == BASE + 'web'
    assert terminal.title().startswith('Renamed')
    assert not errors, errors


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as directory, sync_playwright() as pw:
        ext = Path(directory) / 'extension'
        ext.mkdir()
        (ext / 'manifest.json').write_text(json.dumps({
            'manifest_version': 3, 'name': 'Tab test', 'version': '1.0', 'permissions': ['tabs'],
            'background': {'service_worker': 'worker.js'},
        }))
        (ext / 'worker.js').write_text('chrome.runtime.onInstalled.addListener(() => {});')
        browser = pw.chromium.launch_persistent_context(
            Path(directory) / 'profile', channel='chromium', headless=True,
            args=[f'--disable-extensions-except={ext}', f'--load-extension={ext}'])
        try:
            browser.set_default_timeout(5000)
            exercise(browser)
            print('PASS: native workspace tabs, window moves, drafts, attachments, rename and reopen')
        finally:
            browser.close()
