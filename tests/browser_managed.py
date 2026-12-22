"""Drive the real managed pane with a synthetic authenticated WebSocket peer."""

import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from backend.agent_runtime.session import Fake, Session
from tests.browser_fixture import BrowserDiagnostics, serve_browser_files

CREATED = "2026-01-01T12:07:32+00:00"


def verify(page, origin):
    peers, commands, errors = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    pane = dict(id="test", title="Zeus", role="agent", status="running", managedAgent="claude")
    layout = {"test": {"x": 0, "y": 0, "w": 12, "h": 12}}
    bootstrap = dict(
        sessionToken="test",
        catalog=[],
        replayBoundary=True,
        panes=[pane],
        settingsDefaults={"managedTurnAction": "queue"},
        settings={"workspaces": [{"id": "workspace", "name": "Demo", "layout": layout}]},
    )
    page.route(
        "**/api/**",
        lambda route: route.fulfill(json=bootstrap if "/bootstrap" in route.request.url else {"ticket": "test"}),
    )

    def connect(peer):
        peers.append(peer)
        peer.on_message(lambda message: commands.append(json.loads(message) if isinstance(message, str) else message))
        peer.send(json.dumps({"inputOwner": False, "replayEnd": True}))

    page.route_web_socket("**/ws/term/**", connect)
    page.route_web_socket("**/ws/presence?*", lambda _: None)
    page.goto(origin + "/static/index.html", wait_until="networkidle")
    view = page.locator(".managed-view")
    state = dict(version=1, generation="gen", revision=4, state="idle", provider="claude", messages=[], requests=[])
    peer = wait_for_peer(page, peers, 0)
    peer.send(json.dumps({"managed": state}))
    expect(view.locator("strong")).to_have_text("Idle")
    expect(view.get_by_text("Send", exact=True)).to_be_disabled()
    view.get_by_text("Take control").click()
    peer.send(json.dumps({"inputOwner": True}))
    field = view.get_by_label("Message agent")
    field.fill("test")
    view.get_by_text("Send", exact=True).click()
    expect(field).to_be_disabled()
    page.wait_for_timeout(100)
    cmd = next(c["managed"] for c in commands if isinstance(c, dict) and "managed" in c)
    assert cmd["text"] == "test" and cmd["generation"] == "gen" and cmd["revision"] == 4
    state.update(
        state="working",
        revision=5,
        needsInput=True,
        messages=[
            dict(role="user", source="terminal", text="Check TermGrid main.", sequence=1, createdAt=CREATED),
            dict(role="user", source="aichat", text="Please confirm the timestamps.", sequence=2, createdAt=CREATED),
            dict(role="agent", text="Clean at a517daa.\n<img src=x onerror=alert(1)>", sequence=3, createdAt=CREATED),
        ],
        requests=[
            {"id": "req", "kind": "approval", "detail": "Read synthetic fixture", "choices": ["Allow once", "Deny"]}
        ],
    )
    peer.send(json.dumps({"managed": state, "managedResult": "queued"}))
    expect(view.locator("strong")).to_have_text("Blocked on You")
    expect(view.locator("article b")).to_have_text(["You", "aiChat", "Zeus"])
    expect(view.locator("article time")).to_have_text(["04:07:32"] * 3)
    expect(view.locator("img")).to_have_count(0)
    peer.send(json.dumps({"inputOwner": False}))
    expect(view.get_by_text("Deny")).to_be_disabled()
    peer.send(json.dumps({"inputOwner": True}))
    view.get_by_text("Deny").click()
    page.wait_for_timeout(100)
    assert any(isinstance(c, dict) and c.get("managed", {}).get("answer") == "Deny" for c in commands)
    assert not any(isinstance(c, bytes) for c in commands)
    verify_conversation(page, view, peer, state)
    verify_queue(page, view, peers, commands)
    verify_turn_action(page, view, peers[-1], commands)
    verify_long_title(page)
    assert not errors, errors


def verify_long_title(page):
    title = "Very Long Custom Pane Name <img src=x>"
    page.evaluate("""async ({title, createdAt}) => {
        const {managedPane} = await import('/static/managed.js');
        const host = document.createElement('div');
        host.id = 'title-fixture';
        host.style.cssText = 'position:fixed;inset:0 auto auto 0;width:292px;height:320px;z-index:999';
        document.body.append(host);
        document.documentElement.dataset.theme = 'night';
        let caption = ' ';
        const pane = managedPane(host, () => {}, () => {}, () => caption);
        pane.ownership(true);
        const messages = [
            {role: 'agent', sequence: 1, createdAt, text: 'Long names wrap at narrow widths.'},
            {role: 'user', sequence: 2, createdAt: 'invalid', text: 'Legacy message'},
        ];
        const view = {generation: 'title-fixture', state: 'idle', provider: 'codex', messages};
        pane.receive({...view, revision: 1});
        window.changeFixtureTitle = () => {
            caption = title;
            pane.receive({...view, revision: 2});
        };
    }""", {"title": title, "createdAt": CREATED})
    host = page.locator("#title-fixture")
    expect(host.locator(".managed-sender")).to_have_text(["codex", "You"])
    expect(host.locator(".managed-stamp")).to_have_count(1)
    page.evaluate("window.changeFixtureTitle()")
    expect(host.locator(".managed-sender")).to_have_text([title, "You"])
    expect(host.locator("img")).to_have_count(0)
    assert host.locator(".managed-message-meta").first.evaluate("""(row) => {
        const sender = row.querySelector('.managed-sender');
        const stamp = row.querySelector('.managed-stamp');
        return row.scrollWidth <= row.clientWidth && stamp.getBoundingClientRect().top >= sender.getBoundingClientRect().bottom;
    }""")
    if captures := os.environ.get("TERMGRID_MANAGED_CAPTURES"):
        host.screenshot(path=Path(captures) / "managed-night-292-long-title.png")
    host.evaluate("(el) => el.remove()")


def verify_conversation(page, view, peer, state):
    log = view.get_by_role("article", name="Conversation")
    field = view.get_by_label("Message agent")
    expect(log).to_have_attribute("tabindex", "0")
    assert log.get_attribute("aria-live") is None
    expect(log.locator("time").first).to_have_attribute("datetime", CREATED)
    assert log.locator("time").first.get_attribute("title")
    expect(log.locator(".managed-sep").first).to_have_attribute("aria-hidden", "true")

    def send(**changes):
        state.update(dict(revision=state["revision"] + 1, **changes))
        peer.send(json.dumps({"managed": state, "managedResult": "queued"}))

    def expect_bottom():
        page.wait_for_function("""() => {
            const el = document.querySelector('.managed-view article');
            return el.scrollTop > 0 && el.scrollHeight - el.clientHeight - el.scrollTop <= 1;
        }""")

    original = state["messages"]
    tool = dict(role="tool", sequence=4, text="pytest", output="passed", failed=False)
    send(messages=[*original, tool])
    expect(log.get_by_text("passed", exact=True)).to_be_hidden()
    log.locator("summary").click()
    expect(log.get_by_text("passed", exact=True)).to_be_visible()
    send(messages=[*original, tool, dict(tool, sequence=5, text="build", output="build error", failed=True)])
    expect(log.get_by_text("build error", exact=True)).to_be_visible()
    expect(log.get_by_text("passed", exact=True)).to_be_visible()
    send(state="idle", needsInput=False, requests=[], messages=original)
    expect(view.get_by_role("status").first).to_have_text("Idle")
    captures = os.environ.get("TERMGRID_MANAGED_CAPTURES")
    for theme in ("night", "day"):
        page.evaluate("(theme) => document.documentElement.dataset.theme = theme", theme)
        for width in (292, 472):
            view.evaluate("(el, width) => el.style.width = width + 'px'", width)
            assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
            assert log.evaluate("(el) => el.scrollWidth <= el.clientWidth")
            assert log.evaluate(r"""(log) => {
                const row = log.querySelector('.managed-message-meta');
                const sender = row.querySelector('b');
                const stamp = row.querySelector('time');
                if (Math.abs(sender.offsetTop - stamp.offsetTop) > 4) return false;
                const luminance = color => color.match(/\d+/g).slice(0, 3).map(v => {
                    const c = Number(v) / 255;
                    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
                }).reduce((sum, c, i) => sum + c * [.2126, .7152, .0722][i], 0);
                const surface = luminance(getComputedStyle(log.closest('.managed-view')).backgroundColor);
                return [sender, stamp, log.querySelector('pre')].every(node => {
                    const color = luminance(getComputedStyle(node).color);
                    return (Math.max(color, surface) + .05) / (Math.min(color, surface) + .05) >= 4.5;
                });
            }""")
            if captures:
                view.screenshot(path=Path(captures) / f"managed-{theme}-{width}.png")
    view.evaluate("(el) => el.style.width = ''")

    lines = [dict(role="agent", sequence=i, createdAt=CREATED, text="Same reply\nSame reply") for i in range(1, 41)]
    send(state="working", messages=lines)
    expect(log.locator("pre")).to_have_count(40)
    expect_bottom()

    def scroll_up():
        log.evaluate("(el) => el.scrollTop = 60")

    field.focus()
    scroll_up()
    send(tool="Reading")
    expect(view.get_by_role("status").first).to_have_text("Working · Reading")
    peer.send(json.dumps({"managed": state}))
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert log.evaluate("(el) => el.scrollTop") == 60
    expect(field).to_be_focused()
    assert field.evaluate("(el) => getComputedStyle(el).outlineWidth") == "2px"

    peer.send(json.dumps({"inputOwner": False}))
    expect(field).to_be_disabled()
    assert log.evaluate("(el) => el.scrollTop") == 60
    peer.send(json.dumps({"inputOwner": True}))
    expect(field).to_be_enabled()
    send(queue=[dict(id="follow-up", text="Queued follow-up")])
    expect(view.locator(".queue-box li")).to_have_count(1)
    assert log.evaluate("(el) => el.scrollTop") == 60
    send(queue=[])
    expect(view.locator(".queue-box")).to_be_hidden()
    assert log.evaluate("(el) => el.scrollTop") == 60
    field.focus()

    lines = lines[1:] + [dict(lines[-1], sequence=41)]
    send(messages=lines)
    expect_bottom()
    expect(field).to_be_focused()

    for role, fields in (("tool", {}), ("user", {"source": "terminal", "steer": "fixture"})):
        lines = [dict(role=role, sequence=i, createdAt=CREATED, text="Same entry", **fields)
                 for i in range(1, 41)]
        send(messages=lines)
        expect_bottom()
        scroll_up()
        lines = lines[1:] + [dict(lines[-1], sequence=41)]
        send(messages=lines)
        expect_bottom()
        expect(log.locator("time")).to_have_count(40)
        expect(field).to_be_focused()

    lines = lines[:-1] + [dict(lines[-1], text="A" * 8192)]
    send(messages=lines)
    expect_bottom()
    log.focus()
    page.keyboard.press("ArrowUp")
    assert log.evaluate("(el) => getComputedStyle(el).outlineWidth") == "2px"
    scroll_up()
    send(messages=lines[:-1] + [dict(lines[-1], text="A" * 8191 + "B")])
    expect(log.locator("pre").last).to_have_text("A" * 8191 + "B")
    expect_bottom()
    expect(log).to_be_focused()


def wait_for_peer(page, peers, index):
    for _ in range(100):
        if len(peers) > index:
            return peers[index]
        page.wait_for_timeout(50)
    raise AssertionError("Managed WebSocket did not connect")


def verify_queue(page, view, peers, commands):
    peer = peers[-1]

    session = Session("followups", "codex", Fake())
    session.event("ready", "s")
    session.command(dict(version=1, generation="followups", revision=1, id="first", action="send", text="Check tests"))
    session.event("text", "Running the tests.")

    def refresh(result=None):
        peer.send(json.dumps({"managed": session.snapshot(), "managedResult": result}))

    def accept(action):
        for _ in range(100):
            if commands and commands[-1].get("managed", {}).get("action") == action:
                break
            page.wait_for_timeout(10)
        command = commands.pop()["managed"]
        assert command["action"] == action
        assert session.command(command) == "queued"
        refresh("queued")

    def button(name):
        return view.get_by_role("button", name=name, exact=True)

    refresh("queued")
    field = view.get_by_label("Message agent")
    stamps = view.locator("article time")
    expect(stamps).to_have_count(2)
    created = stamps.evaluate_all("(nodes) => nodes.map(node => node.dateTime)")
    expect(button("Queue")).to_be_enabled()
    field.fill("Run node tests next.")
    field.press("Control+Enter")
    accept("queue")
    expect(field).to_have_value("")
    field.fill("Then summarize results.")
    button("Queue").click()
    accept("queue")
    expect(view.locator(".queue-box li")).to_have_count(2)
    expect(field).to_have_value("")
    previous = len(peers)
    page.reload(wait_until="networkidle")
    peer = wait_for_peer(page, peers, previous)
    refresh()
    expect(view.locator(".queue-box li")).to_have_count(2)
    assert stamps.evaluate_all("(nodes) => nodes.map(node => node.dateTime)") == created
    expect(button("Edit follow-up 1")).to_be_disabled()
    expect(button("Clear all")).to_be_disabled()
    expect(field).to_be_disabled()
    view.evaluate("(el) => { el.style.width = '340px'; }")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Take control").click()
    peer.send(json.dumps({"inputOwner": True}))
    field.fill("Unsaved draft")
    page.once("dialog", lambda dialog: dialog.dismiss())
    button("Edit follow-up 2").click()
    expect(field).to_have_value("Unsaved draft")
    page.once("dialog", lambda dialog: dialog.accept())
    button("Edit follow-up 2").click()
    accept("queue_remove")
    expect(field).to_have_value("Then summarize results.")
    expect(field).to_be_focused()
    button("Queue").click()
    accept("queue")
    button("Interrupt").click()
    accept("interrupt")
    session.event("end", "cancelled")
    refresh()
    expect(view.locator(".queue-box header span")).to_have_text("Paused after interrupt (2)")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Send next").click()
    accept("send_next")
    expect(view.locator(".queue-box li")).to_have_count(1)
    assert session.messages[-1]["text"] == "Run node tests next."
    session.event("end", "failed")
    refresh()
    expect(view.locator(".queue-box header span")).to_have_text("Paused after error (1)")
    button("Discard all").click()
    accept("queue_clear")
    expect(view.locator(".queue-box")).to_be_hidden()
    expect(button("Send")).to_be_enabled()
    session.command(dict(version=1, generation="followups", revision=session.revision,
                         id="second", action="send", text="More tests"))
    for i in range(9):
        session.command(dict(version=1, generation="followups", revision=session.revision,
                             id=f"queue-{i}", action="queue", text="<img src=x> " + "x" * 500))
    for capabilities in (Fake.capabilities, [*Fake.capabilities, "steer"]):
        session.adapter.capabilities = capabilities
        for use_shortcut in (False, True):
            refresh()
            expect(view.locator(".queue-box li")).to_have_count(9)
            expect(button("Queue")).to_be_enabled()
            field.fill("Queue at capacity")
            if use_shortcut:
                field.press("Control+Enter")
            else:
                button("Queue").click()
            accept("queue")
            expect(button("Queue")).to_be_disabled()
            field.fill("Keep this draft")
            command_count = len(commands)
            button("Queue").evaluate("(button) => button.click()")
            field.press("Control+Enter")
            expect(field).to_have_value("Keep this draft")
            expect(view.locator(".queue-box li")).to_have_count(10)
            assert len(commands) == command_count
            button("Remove follow-up 10").click()
            accept("queue_remove")
        field.fill("")
    session.command(dict(version=1, generation="followups", revision=session.revision,
                         id="last", action="queue", text="Tenth follow-up"))
    refresh()
    expect(view.locator(".queue-box li")).to_have_count(10)
    expect(view.locator(".queue-box img")).to_have_count(0)
    expect(button("Queue")).to_be_disabled()
    assert view.locator(".queue-box").evaluate("(el) => el.offsetHeight <= 155 && el.scrollHeight > el.clientHeight")
    assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
    button("Remove follow-up 10").click()
    accept("queue_remove")
    expect(button("Queue")).to_be_enabled()
    button("Clear all").click()
    accept("queue_clear")
    expect(view.locator(".queue-box")).to_be_hidden()


def verify_turn_action(page, view, peer, commands):
    field = view.get_by_label("Message agent")
    settings = page.get_by_role("button", name="Settings", exact=True)
    dialog = page.locator("dialog.settings-dialog[open]")
    choices = dialog.get_by_role("group", name="While agent is working")
    queue = view.get_by_role("button", name="Queue", exact=True)
    steer = view.get_by_role("button", name="Steer", exact=True)
    primary = view.locator("form button[type=submit]")
    state = dict(generation="turn-action", revision=0, state="working", provider="codex",
                 capabilities=["steer"], requests=[], messages=[], queue=[])
    captures = os.environ.get("TERMGRID_MANAGED_CAPTURES")

    def publish(result=None, **changes):
        state.update(changes)
        state["revision"] += 1
        peer.send(json.dumps({"managed": state, "managedResult": result}))

    def open_settings():
        expect(page.locator(".suite-settings")).to_be_hidden()
        settings.evaluate("(button) => button.click()")
        page.locator("nav [data-group=TermGrid]").click()
        page.locator("nav [data-section=terminal]").click()

    def reset_to_default():
        open_settings()
        dialog.get_by_role("button", name="Reset to defaults").click()
        dialog.get_by_role("button", name="Reset", exact=True).click()

    def managed_actions():
        return [command["managed"]["action"] for command in commands
                if isinstance(command, dict) and "managed" in command]

    def dispatch(action, trigger):
        commands.clear()
        trigger()
        expect(field).to_be_disabled()
        assert managed_actions() == [action]

    def assert_command(action, trigger):
        dispatch(action, trigger)
        publish("queued")
        expect(field).to_have_value("")
        expect(field).to_be_focused()

    publish()
    expect(primary).to_have_text("Queue")
    for theme, width in (("night", 292), ("night", 472), ("day", 292), ("day", 472)):
        view.evaluate("(el, width) => { el.style.width = width + 'px'; }", width)
        page.locator("html").evaluate("(el, theme) => { el.dataset.theme = theme; }", theme)
        field.fill("Draft while changing settings")
        open_settings()
        expect(choices.get_by_role("button", name="Queue")).to_have_attribute("aria-pressed", "true")
        if captures:
            dialog.screenshot(path=Path(captures) / f"turn-action-settings-{theme}-{width}.png")
        choices.get_by_role("button", name="Steer").click()
        dialog.get_by_role("button", name="Done").click()
        expect(primary).to_have_text("Steer")
        expect(primary).to_have_attribute("aria-keyshortcuts", "Control+Enter")
        expect(queue).not_to_have_attribute("aria-keyshortcuts", "Control+Enter")
        expect(field).to_have_value("Draft while changing settings")
        expect(field).to_be_focused()
        page.locator("html").evaluate("(el, theme) => { el.dataset.theme = theme; }", theme)
        assert view.evaluate("(el) => el.scrollWidth <= el.clientWidth")
        if width == 292:
            assert view.evaluate("""(el) => {
                const input = el.querySelector('form textarea').getBoundingClientRect();
                const button = el.querySelector('form button').getBoundingClientRect();
                return input.bottom <= button.top;
            }""")
        field.press("ArrowLeft")
        assert field.evaluate("(el) => getComputedStyle(el).outlineWidth") == "2px"
        field.press("Tab")
        expect(steer).to_be_focused()
        assert steer.evaluate("(el) => getComputedStyle(el).outlineWidth") == "2px"
        steer.press("Shift+Tab")
        if captures:
            view.screenshot(path=Path(captures) / f"turn-action-steer-{theme}-{width}.png")
        assert_command("steer", lambda: field.press("Control+Enter"))
        field.fill("Steer with the primary button")
        assert_command("steer", steer.click)

        request = dict(id="approval", kind="approval", detail="Allow fixture?", choices=["Allow once", "Deny"])
        publish(requests=[request], needsInput=True)
        expect(steer).to_be_disabled()
        expect(queue).to_be_enabled()
        commands.clear()
        field.fill("Keep draft during approval")
        field.press("Control+Enter")
        expect(field).to_have_value("Keep draft during approval")
        assert not any(isinstance(command, dict) and "managed" in command for command in commands)
        if captures:
            view.screenshot(path=Path(captures) / f"turn-action-permission-{theme}-{width}.png")
        assert_command("queue", queue.click)

        rejected = dict(role="user", source="terminal", steer=f"rejected-{theme}-{width}", sequence=1,
                        createdAt=CREATED, text="An undelivered steer", rejected=True)
        publish(requests=[], needsInput=False, messages=[rejected])
        expect(view.locator("b.steer-rejected")).to_have_text("You · Steer not delivered")
        expect(page.get_by_text("Steer not delivered. Resend or queue if needed.").last).to_be_visible()
        if captures:
            view.screenshot(path=Path(captures) / f"turn-action-rejected-{theme}-{width}.png")

        field.fill("Draft while resetting settings")
        reset_to_default()
        expect(primary).to_have_text("Queue")
        expect(field).to_have_value("Draft while resetting settings")
        expect(field).to_be_focused()
        page.locator("html").evaluate("(el, theme) => { el.dataset.theme = theme; }", theme)
        if captures:
            view.screenshot(path=Path(captures) / f"turn-action-queue-{theme}-{width}.png")
        assert_command("queue", lambda: field.press("Control+Enter"))

    open_settings()
    choices.get_by_role("button", name="Steer").click()
    dialog.get_by_role("button", name="Done").click()
    expect(primary).to_have_text("Steer")
    open_settings()
    dialog.locator('.dialog-body > input[type=file]').set_input_files(dict(
        name="invalid.json", mimeType="application/json",
        buffer=b'{"version":1,"preferences":{"managedTurnAction":"send","fontSize":20}}',
    ))
    expect(dialog.locator(".settings-utility-status")).to_have_text("Settings file contains an unknown or invalid value.")
    expect(choices.get_by_role("button", name="Steer")).to_have_attribute("aria-pressed", "true")
    page.locator("nav [data-group=Shared]").click()
    expect(page.get_by_label("TermGrid terminal font size", exact=True)).to_have_value("14")
    page.get_by_role("button", name="Close settings").click()
    expect(primary).to_have_text("Steer")

    # Rebind the shortcut with a full queue and no incoming managed event.
    publish(queue=[dict(id=f"full-{index}", text=f"Follow-up {index + 1}") for index in range(10)])
    expect(queue).to_be_disabled()
    expect(steer).to_be_enabled()
    draft = "Keep the draft when the queue is full"
    field.fill(draft)
    composer = field.element_handle()

    reset_to_default()
    expect(primary).to_have_text("Queue")
    expect(primary).to_be_disabled()
    expect(field).to_be_focused()
    commands.clear()
    field.press("Control+Enter")
    expect(field).to_have_value(draft)
    assert managed_actions() == []

    open_settings()
    choices.get_by_role("button", name="Steer").click()
    dialog.get_by_role("button", name="Done").click()
    expect(primary).to_have_text("Steer")
    expect(primary).to_be_enabled()
    expect(field).to_have_value(draft)
    expect(field).to_be_focused()
    dispatch("steer", lambda: field.press("Control+Enter"))

    # Reset and import while that steer is still pending. Only its ack clears the draft.
    with pending_import_trace(page) as trace:
        reset_to_default()
        expect(primary).to_have_text("Queue")
        expect(field).to_be_disabled()
        expect(field).to_have_value(draft)
        open_settings()
        trace.evaluate("trace => trace.startImport()")
        dialog.locator('.dialog-body > input[type=file]').set_input_files({
            "name": "steer.json",
            "mimeType": "application/json",
            "buffer": b'{"version":1,"preferences":{"managedTurnAction":"steer"}}',
        })
        expect(primary).to_have_text("Steer")
        response = page.wait_for_function("trace => trace.importResponse()", arg=trace, timeout=10000).json_value()
        assert response["status"] and 200 <= response["status"] < 300, response
        expect(primary).to_have_text("Steer")
        expect(primary).to_be_disabled()
        expect(field).to_be_disabled()
        expect(field).to_have_value(draft)
        assert field.evaluate("(el, original) => el === original", composer)
        assert managed_actions() == ["steer"]
    publish("queued")
    expect(field).to_have_value("")
    expect(field).to_be_focused()

    publish(capabilities=[], queue=[])
    expect(primary).to_have_text("Queue")
    expect(steer).to_have_count(0)
    field.fill("Fallback on an unsupported pane")
    assert_command("queue", lambda: field.press("Control+Enter"))


@contextmanager
def pending_import_trace(page):
    """Track the pending reset/import without delaying either settings write."""
    trace = page.evaluate_handle("""() => {
        const events = [];
        const inputs = new WeakMap();
        let inputSequence = 0;
        let requestSequence = 0;
        const panel = document.querySelector('.suite-settings');
        const readState = () => {
            const dialog = panel.querySelector('dialog[open]');
            const input = dialog?.querySelector('input[type=file]');
            if (input && !inputs.has(input)) inputs.set(input, ++inputSequence);
            const primary = document.querySelector('.managed-view form button[type=submit]');
            return {
                open: !!dialog, input: inputs.get(input) ?? null,
                status: dialog?.querySelector('.settings-utility-status')?.textContent ?? '',
                primary: primary?.textContent, disabled: primary?.disabled,
                saveError: Array.from(document.querySelectorAll('.notice'))
                    .some(notice => notice.textContent.includes('E_SETTINGS_SAVE')),
            };
        };
        let previous = readState();
        const record = (event, details = {}) => {
            events.push({ event, ms: performance.now(), ...readState(), ...details });
        };
        const observer = new MutationObserver(() => {
            const current = readState();
            if (current.open !== previous.open || current.input !== previous.input) record('dialog changed');
            if (current.status !== previous.status) record('utility status changed');
            if (current.primary !== previous.primary) record('primary label changed');
            if (current.saveError && !previous.saveError) record('E_SETTINGS_SAVE');
            previous = current;
        });
        observer.observe(document.body, {
            subtree: true, childList: true, characterData: true, attributes: true,
            attributeFilter: ['open', 'disabled'],
        });
        const changed = event => {
            if (!event.target.matches('input[type=file]')) return;
            record('change');
            const file = event.target.files[0];
            if (!file) return;
            const read = file.text.bind(file);
            file.text = () => {
                record('read started');
                const result = read();
                result.then(
                    contents => record('read resolved', { length: contents.length }),
                    error => record('read rejected', { error: error.name }),
                );
                return result;
            };
        };
        const closed = () => record('close');
        panel.addEventListener('change', changed, true);
        panel.addEventListener('close', closed, true);
        const fetch = window.fetch;
        const requests = [];
        let importing = false;
        window.fetch = function (path, options) {
            if (path !== '/api/settings' || options?.method !== 'PUT') return fetch.call(this, path, options);
            const value = JSON.parse(options.body).settings.managedTurnAction;
            const action = ['queue', 'steer'].includes(value) ? value : null;
            const request = { id: ++requestSequence, action, importing, status: null, failure: null };
            requests.push(request);
            record('settings PUT', { id: request.id, action });
            const response = fetch.call(this, path, options);
            response.then(result => {
                request.status = result.status;
                record('settings response', { id: request.id, action, status: result.status });
            }, error => {
                request.failure = error.name;
                record('settings request failed', { id: request.id, action, failure: error.name });
            });
            return response;
        };
        record('before pending reset');
        return {
            startImport() {
                importing = true;
                record('before import');
            },
            importResponse() {
                const request = requests.find(item => item.importing && item.action === 'steer');
                if (!request) return null;
                if (request.status >= 200 && request.status < 300) return request;
                if ((request.status !== null || request.failure) && readState().saveError) return request;
                return null;
            },
            finish() {
                record('assertion settled');
                observer.disconnect();
                panel.removeEventListener('change', changed, true);
                panel.removeEventListener('close', closed, true);
                window.fetch = fetch;
                return events;
            },
        };
    }""")
    failed = True
    try:
        yield trace
        failed = False
    finally:
        try:
            events = trace.evaluate("trace => trace.finish()")
            if failed or os.environ.get("TERMGRID_BROWSER_DIAGNOSTICS"):
                print(f"Pending steer import: {json.dumps(events)}", file=sys.stderr)
            trace.dispose()
        except Exception as diagnostic_error:
            if not failed:
                raise
            print(f"Pending steer import trace unavailable: {diagnostic_error}", file=sys.stderr)



if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    with serve_browser_files(root / "static") as origin, BrowserDiagnostics() as diagnostics:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=os.environ.get("TERMGRID_TEST_BROWSER")
            )
            page = browser.new_page(viewport={"width": 850, "height": 530}, timezone_id="America/Los_Angeles")
            diagnostics.watch(page, "managed")
            page.route("**/static/**", lambda route: route.continue_(url=route.request.url.replace("/static/", "/")))
            verify(page, origin)
            browser.close()
