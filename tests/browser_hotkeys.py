"""Headless DTU keymap exercise with a simulated native bridge and local chat."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[1]
chat = root.parent / "aiChat/static"


def check(page, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(4000)
    page.add_init_script("""if (top === window) {
      window.chrome ??= {};
      window.chrome.webview = {
        addEventListener(_, fn) { window.deliver = data => fn({data}); },
        postMessage(msg) { window.lastMessage = msg; }
      };
      const workspaces = ['one','two','three','four'].map(id=>({id,name:id,host:'webview2',layout:{}}));
      Object.assign(workspaces[0], {type:'web',url:'termgrid://aichat'});
      localStorage.setItem('termgrid-mock-settings', JSON.stringify({workspaces}));
    }""")
    # Load the real embedded shortcut adapter with a minimal composer.
    page.route('http://127.0.0.1:52041/**', lambda route: route.fulfill(
        content_type='text/html', body="""<input id="suite-volume"><textarea></textarea>
        <h3>Composer shortcuts</h3>
        <div class="settings-field"><select id="setting-send-key"></select></div>
        <div class="settings-field"><select id="setting-newline-key"></select></div>
        <input id="setting-attention-color"><button id="setting-attention-color-reset"></button>
        <button id="send"></button><button id="job-send"></button><div id="shortcut-hints"></div>
        <script>const UI_PREF_STORAGE={composer_shortcuts:'pair'};
        localStorage.setItem('pair','Alt+Enter|Enter');</script>
        <script>""" + (chat / 'composer-settings.js').read_text(encoding='utf8') + """</script>
        <script>""" + (chat / 'suite-settings.js').read_text(encoding='utf8').split('(() => {')[0] +
        """connectSuite({product:'aichat',connect(){},preferences(){document.title='ready'}})</script>"""))
    page.goto(url + '#desktop=one')
    page.wait_for_function("window.lastMessage?.action==='ready'")
    page.evaluate("deliver({order:['two','one','three','four'],detached:[]})")
    frame = page.frame_locator('.web-workspace iframe')
    frame.locator('textarea').click()
    page.wait_for_function("!!document.querySelector('.embedded-aichat')")
    for key, action in [('F11','fullscreen'), ('F5','refresh'), ('Control+r','refresh'),
                        ('Control+F5','reload'), ('Control+Shift+r','reload'),
                        ('Control+w','close'), ('Alt+w','close')]:
        page.evaluate('window.lastMessage=null')
        page.keyboard.press(key)
        page.wait_for_function('a=>window.lastMessage?.action===a', arg=action)
    page.keyboard.press('Alt+F1')
    page.wait_for_function("window.lastMessage?.target==='two'")
    page.evaluate("deliver({accelerator:'Alt+F4'})")
    assert page.evaluate('lastMessage') == {'action':'select','target':'four'}
    page.keyboard.press('F12')
    page.locator('nav [data-section=hotkeys]').click()
    expect(page.get_by_label('Send message', exact=True)).to_have_value('Alt+Enter')
    page.get_by_label('Send message', exact=True).select_option('Ctrl+Enter')
    expect(frame.locator('#setting-send-key')).to_be_hidden()
    expect(frame.locator('#shortcut-hints')).to_contain_text('Ctrl+Enter to send')
    page.get_by_label('New line', exact=True).select_option('Enter')
    page.get_by_role('button', name='Delete · Close window').click()
    page.evaluate('window.lastMessage=null')
    page.keyboard.press('Control+w')
    page.keyboard.press('Alt+w')
    assert page.evaluate('lastMessage') is None
    page.get_by_role('button', name='Edit · Toggle fullscreen').click()
    page.get_by_text('+ Record', exact=True).click()
    page.mouse.click(550, 400, button='middle')
    expect(page.locator('[data-binding=fullscreen]')).to_contain_text('Middle-click')
    page.mouse.click(550, 400, button='middle')
    assert page.evaluate('lastMessage.action') == 'fullscreen'
    page.keyboard.down('Control')
    page.mouse.wheel(0, -120)
    page.keyboard.up('Control')
    page.wait_for_function("window.lastMessage?.action==='zoomIn'")
    page.get_by_role('button', name='Delete · Emergency Stop').click()
    page.locator('nav [data-section=terminal]').click()
    expect(page.locator('#settings-brake')).to_have_value('disabled')
    page.locator('nav [data-section=hotkeys]').click()
    expect(page.locator('[data-binding=stop]')).to_contain_text('Unmapped')
    page.locator('nav [data-section=terminal]').click()
    page.locator('#settings-brake').select_option('enabled')
    page.locator('nav [data-section=hotkeys]').click()
    expect(page.locator('[data-binding=stop]')).to_contain_text('Esc ×5')
    assert not errors, errors


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(root))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                check(browser.new_page(), f'http://127.0.0.1:{server.server_port}/static/index.html?mock=1')
                browser.close()
        finally:
            server.shutdown()
    print('PASS: embedded shortcuts, native dispatch, remapping and emergency preferences')
