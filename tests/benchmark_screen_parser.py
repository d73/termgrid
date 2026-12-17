"""Run a disposable Windows ConPTY and headless Chromium screen-parser baseline."""

import argparse
import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from backend.diagnostics import PARSER_DIAGNOSTICS_ENV, PARSER_LOG_NAME
from backend.jsonc import Document
from backend.layout_config import make_id
from tests._test_paths import ROOT, TEMP
from tests.layout_fixture import RetryTemporaryDirectory, isolated_app, write_layout

OUTPUT = ROOT / "tests" / "fixtures" / "screen_parser_output.py"
VIEWPORT = {"width": 1440, "height": 900}
MARKER = re.compile(rb"PARSER_TICK:(\d{19})")


def fixture(directory, pane_count, port):
    source = Document(ROOT / "config" / "layouts" / "derek.jsonc").root.value["workspaces"]
    workspaces, recipes = [], {}
    mask = {}
    for workspace in source:
        panes = []
        for member in workspace["panes"]:
            if isinstance(member, str):
                member = {"name": member, "template": member}
            pane_id = member.get("id") or make_id(member["name"], "pane")
            panes.append({"id": pane_id, "name": member["name"], "template": pane_id})
            mask[pane_id] = member["template"] not in {"cmd", "powershell"}
        workspaces.append({"workspace": workspace["workspace"], "panes": panes})
    assert len(mask) == 13, "Update the benchmark if the reference layout changes"
    for index in range(pane_count - len(mask)):
        pane_id = f"benchExtra{index + 1}"
        mask[pane_id] = True
        workspaces[-1]["panes"].append({"id": pane_id, "name": pane_id, "template": pane_id})
    for pane_id, bridged in mask.items():
        recipes[pane_id] = {
            "executable": sys.executable, "args": ["-B", "-u", str(OUTPUT), str(directory / "start")],
            "cwd": str(directory), "autoStart": True, "ptyBridge": bridged,
        }
    layout = write_layout(directory, workspaces, recipes=recipes, port=port, keep_running=True, profile="parser-bench")
    return layout, workspaces, mask


def wait_ready(server, base, count):
    deadline = time.monotonic() + 45
    while server.poll() is None and time.monotonic() < deadline:
        with contextlib.suppress(OSError):
            with urlopen(base + "/api/bootstrap", timeout=1) as response:
                panes = json.load(response)["panes"]
            if len(panes) == count and all(pane["status"] == "running" for pane in panes):
                return
        time.sleep(0.1)
    raise RuntimeError("Not all benchmark panes reached running state")


def latency(values):
    ordered = sorted(values)
    if not ordered:
        raise AssertionError("No responsiveness samples")
    return {"count": len(ordered), "p50Ms": round(ordered[(len(ordered) - 1) // 2], 2), "maxMs": round(ordered[-1], 2)}


def browser_run(base, workspaces, directory, pane_count, executable):
    resize = defaultdict(list)
    output_ms, input_ms, errors = [], [], []
    last_tick = {}
    acknowledgements = {}

    def watch(ws):
        if "/ws/term/" not in ws.url:
            return
        pane_id = ws.url.split("/ws/term/", 1)[1].split("?", 1)[0]
        tail = b""
        live = False

        def received(payload):
            nonlocal live, tail
            if not isinstance(payload, bytes):
                if json.loads(payload).get("replayEnd") is True:
                    live = True
                    tail = b""
                return
            if not live:
                return
            data = tail + payload
            now = time.time_ns()
            for match in MARKER.finditer(data):
                sent = int(match[1])
                elapsed = now - sent
                if sent > last_tick.get(pane_id, 0) and elapsed >= 0:
                    output_ms.append(elapsed / 1e6)
                last_tick[pane_id] = max(sent, last_tick.get(pane_id, 0))
            match = re.search(rb"PARSER_ACK:(probe\d+)\r?\n", data)
            if match:
                acknowledgements.setdefault(match[1], time.perf_counter())
            tail = data[-64:]

        def sent(payload):
            if isinstance(payload, str) and "resize" in payload:
                resize[pane_id].append(tuple(json.loads(payload)["resize"]))

        ws.on("framereceived", received)
        ws.on("framesent", sent)

    with sync_playwright() as playwright:
        options = {"executable_path": executable} if executable else {"channel": "chrome"}
        browser = playwright.chromium.launch(headless=True, args=["--disable-gpu"], **options)
        page = browser.new_page(viewport=VIEWPORT)
        page.on("websocket", watch)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base)
        page.locator(".tab-status[data-status=running]").first.wait_for(timeout=15000)
        (directory / "start").touch()
        started = time.monotonic()
        for index, workspace in enumerate(workspaces):
            page.locator(f'.tab[data-workspace-index="{index}"] .tab-label').click()
            pane_id = workspace["panes"][0]["id"]
            tile = page.locator(f'.tile[data-pane="{pane_id}"]')
            tile.locator(".xterm-helper-textarea").focus()
            tile.locator(".read-only").wait_for(state="hidden", timeout=10000)
            for delta in (8, 16, 24, 32, 0):
                page.set_viewport_size(VIEWPORT | {"width": VIEWPORT["width"] + delta})
            for probe in range(3):
                token = f"probe{index}{probe}"
                page.keyboard.type(token)
                began = time.perf_counter()
                page.keyboard.press("Enter")
                while token.encode() not in acknowledgements and time.perf_counter() - began < 5:
                    page.wait_for_timeout(10)
                assert token.encode() in acknowledgements, f"No terminal response from {pane_id} for {token}"
                input_ms.append((acknowledgements[token.encode()] - began) * 1000)
                page.wait_for_timeout(1000)
            page.wait_for_timeout(max(0, (started + (index + 1) * 12 - time.monotonic()) * 1000))
        deadline = time.monotonic() + 15
        while len(list(directory.glob("done-*"))) != pane_count and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert len(list(directory.glob("done-*"))) == pane_count, "Not every PTY finished the synthetic output"
        assert not errors, errors
        browser_version = browser.version
        browser.close()
    return {
        "browser": browser_version,
        "resizeFrames": sum(map(len, resize.values())),
        "resizeFramesByPane": {pane: len(sizes) for pane, sizes in resize.items()},
        "input": latency(input_ms),
        "liveOutput": latency(output_ms),
    }


def summarize(path, mask, expect_unbridged_disabled):
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    counts = Counter((record["paneId"], record["sessionGeneration"]) for record in records if record["final"])
    expected = {pane for pane, bridged in mask.items() if bridged or not expect_unbridged_disabled}
    assert expected <= {pane for pane, _ in counts}, "Missing final summaries"
    assert len(counts) == len({pane for pane, _ in counts}) and set(counts.values()) == {1}, "Duplicate final summaries"
    assert any(not record["final"] for record in records), "No periodic summaries"
    totals = {}
    for group, matches in (("bridged", True), ("unbridged", False)):
        selected = [record for record in records if mask[record["paneId"]] == matches]
        totals[group] = {key: sum(record[key] for record in selected) for key in ("calls", "bytes", "cpuNs", "wallNs")}
    assert totals["bridged"]["bytes"] > 0, "No bridged output was parsed"
    assert (totals["unbridged"]["bytes"] == 0) == expect_unbridged_disabled, "Unexpected unbridged parser traffic"
    return totals


def run(pane_count, browser, expect_unbridged_disabled):
    with RetryTemporaryDirectory(prefix=f"termgrid-parser-{pane_count}-", dir=TEMP) as temporary:
        directory = Path(temporary)
        app = isolated_app(directory)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        layout, workspaces, mask = fixture(directory, pane_count, port)
        base = f"http://127.0.0.1:{port}"
        data = app / "logs" / "runtime" / "parser-bench"
        env = os.environ | {
            "TERMGRID_INSTANCE_CONFIG": str(layout), "TERMGRID_STATIC_DIR": str(app / "static"),
            PARSER_DIAGNOSTICS_ENV: "1",
        }
        log = directory / "server.log"
        with log.open("w", encoding="utf-8") as stream:
            server = subprocess.Popen(
                [sys.executable, "-B", "-m", "backend.service"], cwd=app, env=env, stdout=stream,
                stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                wait_ready(server, base, pane_count)
                responsiveness = browser_run(base, workspaces, directory, pane_count, browser)
            except Exception:
                print(log.read_text(encoding="utf-8", errors="replace")[-5000:], file=sys.stderr)
                raise
            finally:
                control = data / f".termgrid-control-{port}.json"
                if server.poll() is None and control.is_file():
                    token = json.loads(control.read_text(encoding="utf-8"))["token"]
                    stop = Request(
                        base + "/api/control/stop?force=true", method="POST", headers={"X-Control-Token": token},
                    )
                    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                        urlopen(stop, timeout=3).close()
                        server.wait(timeout=15)
                if server.poll() is None:
                    server.kill()
                    server.wait(timeout=5)
        assert server.returncode == 0, "Did not stop the benchmark server cleanly"
        return {
            "paneCount": pane_count, **responsiveness,
            "parser": summarize(data / PARSER_LOG_NAME, mask, expect_unbridged_disabled),
        }


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--panes", required=True, type=int, choices=(13, 21))
    arguments.add_argument("--browser", default=os.environ.get("TERMGRID_TEST_BROWSER"))
    arguments.add_argument("--expect-unbridged-disabled", action="store_true")
    args = arguments.parse_args()
    print(json.dumps(run(args.panes, args.browser, args.expect_unbridged_disabled), indent=2))
