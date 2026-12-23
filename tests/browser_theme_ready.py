"""Run python -m tests.browser_theme_ready with a sibling aiChat checkout."""
import sys

from playwright.sync_api import sync_playwright
from tests.browser_fixture import serve_browser_files
from tests.browser_theme_roles import ROOT, CHAT, PACK

sys.path.insert(0, str(CHAT / "tests/browser"))
from side_panels import mock_chat_routes
from chat_timeline import message, send


def check_theme(page, url):
    pending = []

    def hold(route):
        pending.append(route)
        page.evaluate("window.fileRequests = (window.fileRequests || 0) + 1")

    page.route("**/api/theme-packs", lambda r: r.fulfill(json=["test.css"]))
    page.route("**/api/theme-packs/file?*", hold)
    page.add_init_script("""localStorage.setItem('termgrid-theme-packs-v1',
        JSON.stringify({active:'test.css'}))""")
    page.goto(url + "/static/index.html?mock=1")
    page.wait_for_selector(".tile")
    for version, color in enumerate(["#132938", "#567890", None], 1):
        if version > 1:
            # Simulate a missed storage event while suspended.
            page.evaluate("""updated => {
                localStorage.setItem('termgrid-theme-packs-v1', JSON.stringify({active:'test.css', updated}));
                document.dispatchEvent(new Event('visibilitychange'));
            }""", version)
        page.wait_for_function("v => window.fileRequests === v", arg=version, timeout=2500)
        assert page.evaluate("getComputedStyle(document.body).opacity") == "0"
        if color:
            pending.pop().fulfill(json=PACK.replace("#132938", color))
        page.wait_for_function("!document.documentElement.hasAttribute('data-theme-pending')", timeout=4000)
        current = page.evaluate("suitePacks.current()")
        if color:
            assert color in current
        else:
            assert current == ""
            pending.pop().abort()
    print("PASS delayed theme, stale tab and timeout fallback")


def check_chat(page, url):
    def connect(socket):
        socket.on_message(lambda _: None)
        send(socket, "history", messages=[])
        send(socket, "history_complete", has_more={})

    mock_chat_routes(page, connect)
    page.goto(url + "/static/index.html")
    page.wait_for_function("!!window.appendMessage && !historyLoading")
    page.wait_for_function("!document.documentElement.hasAttribute('data-theme-pending')", timeout=2000)
    rows = [message(i, "Registration", "system", sender="system", channel="system",
                    timestamp=1764580800 + offset,
                    system_event={"category": "agents", "action": "registered", "agent": str(i)})
            for i, offset in enumerate([0, 1, 10, 11], 1)]
    page.evaluate("rows => rows.forEach(row => appendMessage(row))", rows)
    assert page.locator(".system-registration-group li").count() == 3
    assert page.locator("#messages > #message-4").count() == 1
    scrolls = page.evaluate("""async rows => {
        const timeline = document.getElementById('timeline');
        let calls = 0;
        timeline.scrollTo = () => calls++;
        rows.forEach(row => appendMessage(row));
        await new Promise(requestAnimationFrame);
        return calls;
    }""", [message(i, "burst") for i in range(10, 30)])
    assert scrolls == 1, scrolls
    print("PASS System registration windows and 20-message burst")


def check_embedded(page, grid, chat):
    def connect(socket):
        socket.on_message(lambda _: None)
        send(socket, "history", messages=[])
        send(socket, "history_complete", has_more={})

    mock_chat_routes(page, connect)
    page.goto(grid + "/static/")
    with page.expect_event("framenavigated") as navigation:
        page.evaluate("""url => {
            const frame = document.createElement('iframe');
            frame.src = url;
            document.body.append(frame);
        }""", chat + "/static/index.html")
    frame = navigation.value
    frame.wait_for_function("!!window.appendMessage && !historyLoading", timeout=2000)
    assert frame.evaluate("getComputedStyle(document.body).opacity") == "0"
    page.evaluate("""source => {
        const child = document.querySelector('iframe').contentWindow;
        child.postMessage({suite:'settings-v1', action:'hello'}, '*');
        child.postMessage({suite:'settings-v1', action:'pack', source}, '*');
    }""", PACK)
    frame.wait_for_function("!document.documentElement.hasAttribute('data-theme-pending')", timeout=1500)
    assert "#132938" in frame.evaluate("suitePacks.current()")
    print("PASS embedded chat waits for host theme")


if __name__ == "__main__":
    with sync_playwright() as pw, serve_browser_files(ROOT) as grid, serve_browser_files(CHAT) as chat:
        browser = pw.chromium.launch()
        check_theme(browser.new_page(), grid)
        check_chat(browser.new_page(), chat)
        check_embedded(browser.new_page(), grid, chat)
        browser.close()
