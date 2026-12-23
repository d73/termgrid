"""Run python -m tests.browser_wallpaper_alignment from TermGrid with sibling aiChat."""
from playwright.sync_api import expect, sync_playwright

from tests.browser_theme_ready import ROOT, CHAT, serve_browser_files, mock_chat_routes, send
from tests.browser_theme_roles import SNAPSHOT, install

PACK = """.wallpaper-room, .wallpaper-teambuilder, .wallpaper-termgrid {
    background-image: url(data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==);
    --fit: fill; --opacity: 88; --blur: 0;
}"""


def verify(page, grid, chat):
    def connect(socket):
        socket.on_message(lambda _: None)
        send(socket, "history", messages=[])
        send(socket, "history_complete", has_more={})

    mock_chat_routes(page, connect)
    page.route("**/api/theme-packs", lambda route: route.fulfill(json=[]))
    page.goto(grid + "/static/index.html?mock=1")
    page.wait_for_selector(".tile")
    install(page, PACK)
    page.evaluate("""async snapshot => {
        const {openTeams} = await import('/static/teams.js');
        const panel = document.querySelector('#team-panel');
        panel.hidden = false;
        await openTeams({request: async path => path.endsWith('providers') ? {} : snapshot}, true, panel);
    }""", SNAPSHOT)
    measure = """el => {
        const s = getComputedStyle(el, '::before');
        return [el.getBoundingClientRect().top + parseFloat(s.top), parseFloat(s.height),
                parseFloat(s.width), s.backgroundSize, s.backgroundPosition];
    }"""
    sizes = [(1280, 800), (900, 960)]
    for width, height in sizes:
        page.set_viewport_size(dict(width=width, height=height))
        baseline = page.locator("body").evaluate(measure)
        builder = page.locator(".team-wizard").evaluate(measure)
        print("terminal", baseline, "builder", builder)
        assert baseline == builder == [0, height, width, "cover", "50% 50%"]

    page.evaluate("""url => {
        document.querySelector('#team-panel').hidden = true;
        document.querySelector('.grid').hidden = true;
        const view = document.querySelector('#web-workspace-template').content.firstElementChild.cloneNode(true);
        view.hidden = false;
        view.querySelector('iframe').src = url;
        document.querySelector('.workspace-views').append(view);
    }""", chat + "/static/index.html")
    frame = page.locator(".embedded-aichat iframe")
    frame.wait_for(timeout=5000)
    room = frame.content_frame.locator("#app")
    page.frames[1].wait_for_function("window.suitePacks?.current().includes('wallpaper-room')", timeout=4000)
    for width, height in sizes:
        page.set_viewport_size(dict(width=width, height=height))
        expect(room).to_have_css("--workspace-height", f"{height}px")
        expect(frame).to_be_visible()
        actual = room.evaluate(measure)
        actual[0] += frame.bounding_box()["y"]
        print("chat", actual)
        assert actual == page.locator("body").evaluate(measure)


if __name__ == "__main__":
    with sync_playwright() as pw, serve_browser_files(ROOT) as grid, serve_browser_files(CHAT) as chat:
        browser = pw.chromium.launch()
        verify(browser.new_page(), grid, chat)
        browser.close()
