"""Exercise static and inline pane badges through the real workspace UI."""
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ARTWORK = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M6 6h12v12H6z"/></svg>'


def configure_catalog(route):
    response = route.fetch()
    route.fulfill(response=response, body=response.text() + """
const artwork = { colors: ['#123456', '#654321'] };
mockBootstrap.catalog.find(recipe => recipe.id === 'planner').badge = {
  ...artwork, iconFile: 'assets/badges/fixture.svg',
};
mockBootstrap.catalog.find(recipe => recipe.id === 'writer').badge = {
  ...artwork, fillPath: 'M6 6h12v12H6z',
};
mockBootstrap.catalog.find(recipe => recipe.id === 'builder').badge = {
  ...artwork, iconFile: 'assets/badges/missing.svg',
};
mockBootstrap.catalog.find(recipe => recipe.id === 'powershell').badge = {
  ...artwork, iconFile: 'assets/badges/fixture.svg',
};
""")


def check_badges(page, base_url):
    page.route('**/static/mock.js', configure_catalog)
    page.route('**/static/assets/badges/fixture.svg',
               lambda route: route.fulfill(content_type='image/svg+xml', body=ARTWORK))
    page.route('**/static/assets/badges/missing.svg',
               lambda route: route.fulfill(status=404))
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(base_url + '/static/index.html?mock=1', wait_until='networkidle')
    file_badge = page.locator('[data-pane="planner"] .agent-badge')
    inline_badge = page.locator('[data-pane="writer"] .agent-badge')
    file_glyph = file_badge.locator('.badge-mask')
    inline_glyph = inline_badge.locator('svg .badge-fill')
    fallback = page.locator('[data-pane="builder1"] .agent-badge')
    expect(fallback.locator('svg path')).to_have_attribute('d', 'M4 5h16v14H4z M7 9l3 3-3 3 M12 16h4')
    expect(fallback.locator('.badge-mask')).to_have_count(0)
    expect(file_badge.locator('svg')).to_have_count(0)
    expect(file_glyph).to_have_css('mask-image', f'url("{base_url}/static/assets/badges/fixture.svg")')
    for theme in ('day', 'night'):
        page.locator('html').evaluate('(root, theme) => root.dataset.theme = theme', theme)
        expect(file_glyph).to_have_css('width', '14px')
        expect(file_glyph).to_have_css('height', '14px')
        expect(file_glyph).to_have_css('background-color', 'rgb(255, 255, 255)')
        expect(inline_glyph).to_have_css('fill', 'rgb(255, 255, 255)')
        expect(file_badge).to_have_css('background-image', inline_badge.evaluate(
            'badge => getComputedStyle(badge).backgroundImage'))

    page.locator('[data-action="add-workspace"]').click()
    page.get_by_label('Workspace name').fill('Badge test')
    page.get_by_label('Workspace name').press('Enter')
    expect(page.locator('.dialog [data-template="planner"] .badge-mask')).to_have_css('width', '19px')
    page.get_by_role('button', name='Add Planner').click()
    expect(page.locator('.shell-picker [data-template="powershell"] .badge-mask')).to_have_css('width', '13px')
    assert not errors, errors


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(ROOT)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=os.environ.get('TERMGRID_TEST_BROWSER') or None,
            )
            check_badges(browser.new_page(viewport={'width': 1100, 'height': 900}),
                         f'http://127.0.0.1:{server.server_port}')
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    print('PASS: static badge mask, inline parity, missing asset fallback, and three badge sizes')
