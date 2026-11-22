"""Opt-in hidden server/real ConPTY test on an isolated data directory and port."""

import asyncio
import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP

SERVER_PYTHON = (
    str(Path(sys.executable).with_name("pythonw.exe"))
    if os.environ.get("TERMGRID_TEST_PYTHONW") == "1"
    else sys.executable
)


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_CONPTY") == "1", "opt-in Windows ConPTY test")
class ServerIntegrationTest(unittest.TestCase):
    def test_failed_hidden_start_is_written_to_log(self):
        with tempfile.TemporaryDirectory(prefix="termgrid-start-fail-", dir=TEMP) as tmp:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            (Path(tmp) / "panes.json").write_text("{invalid", encoding="utf-8")
            env = os.environ | {"TERMGRID_DATA_DIR": tmp, "TERMGRID_PORT": str(port)}
            result = subprocess.run(
                [sys.executable, "-m", "termgrid.control", "start"],
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=25,
            )
            self.assertNotEqual(result.returncode, 0)
            log = (Path(tmp) / "termgrid.log").read_text(encoding="utf-8")
            self.assertIn("JSONDecodeError", log)

    def test_crash_releases_lock_and_replaces_stale_control_file(self):
        with tempfile.TemporaryDirectory(prefix="termgrid-restart-test-", dir=TEMP) as tmp:
            marker = Path(tmp) / "child.pid"
            script = Path(tmp) / "tree.py"
            script.write_text(
                "import subprocess,sys,time,pathlib\n"
                'p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])\n'
                "pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            (Path(tmp) / "panes.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "tree",
                            "title": "Tree",
                            "role": "cmd",
                            "command": [sys.executable, str(script), str(marker)],
                            "cwd": tmp,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            env = os.environ | {"TERMGRID_DATA_DIR": tmp, "TERMGRID_PORT": str(port)}
            base = f"http://127.0.0.1:{port}"
            path = Path(tmp) / f".termgrid-control-{port}.json"
            children = []

            def start():
                child = subprocess.Popen(
                    [SERVER_PYTHON, "-m", "termgrid.service"],
                    cwd=ROOT,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                children.append(child)
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    try:
                        urllib.request.urlopen(base + "/api/health", timeout=0.2).close()
                        return child
                    except OSError:
                        if child.poll() is not None:
                            self.fail("server exited before startup")
                        time.sleep(0.1)
                self.fail("server did not start")

            try:
                first = start()
                old = json.loads(path.read_text())["token"]
                bootstrap = json.load(urllib.request.urlopen(base + "/api/bootstrap"))
                headers = {
                    "Origin": base,
                    "X-Termgrid-Token": bootstrap["sessionToken"],
                    "Content-Type": "application/json",
                }
                req = urllib.request.Request(base + "/api/panes/tree/start", data=b"{}", headers=headers, method="POST")
                urllib.request.urlopen(req, timeout=5).close()
                deadline = time.monotonic() + 10
                while (not marker.exists() or not marker.stat().st_size) and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertTrue(marker.exists(), "descendant did not start")
                pid = int(marker.read_text())
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel.WaitForSingleObject.restype = wintypes.DWORD
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x00100000, False, pid)
                self.assertTrue(handle)
                first.kill()
                first.wait(timeout=5)
                try:
                    self.assertEqual(kernel.WaitForSingleObject(handle, 10000), 0, "descendant survived server crash")
                finally:
                    kernel.CloseHandle(handle)
                self.assertTrue(path.exists())
                second = start()
                new = json.loads(path.read_text())["token"]
                self.assertNotEqual(old, new)
                req = urllib.request.Request(
                    base + "/api/control/stop?force=true",
                    data=b"{}",
                    method="POST",
                    headers={"X-Control-Token": new, "Content-Type": "application/json"},
                )
                urllib.request.urlopen(req, timeout=2).close()
                self.assertEqual(second.wait(timeout=10), 0)
            finally:
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=5)

    def test_pty_websocket_and_owned_stop(self):
        import websockets

        with tempfile.TemporaryDirectory(prefix="termgrid-server-test-", dir=TEMP) as tmp:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            data = Path(tmp)
            frozen = os.environ.get("TERMGRID_TEST_FROZEN_EXE")
            launcher_command = [r"C:\Windows\System32\cmd.exe", "/Q", "/K"]
            if frozen:
                from termgrid.default_panes import portable_default_panes, resolve_portable_panes

                launcher_command = resolve_portable_panes(portable_default_panes(), Path(frozen).parent)[0]["command"]
            short_command = [r"C:\Windows\System32\cmd.exe", "/Q", "/C", "echo", "TERMGRID_SHORT_REPLAY"]
            if frozen:
                bootstrap = Path(frozen).parent / "_bootstrap"
                wrapper = data / "fake_wrapper.py"
                wrapper.write_text("import regex\nprint('TERMGRID_SHORT_REPLAY', flush=True)\n", encoding="utf-8")
                short_command = [str(bootstrap / "python.exe"), str(bootstrap / "wrapper_runner.py"), str(wrapper)]
            (data / "panes.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "test",
                            "title": "Test",
                            "role": "cmd",
                            "command": launcher_command,
                            "cwd": tmp,
                        },
                        {
                            "id": "short",
                            "title": "Short",
                            "role": "cmd",
                            "command": short_command,
                            "cwd": tmp,
                        },
                    ]
                ),
                encoding="utf-8",
            )
            env = os.environ | {"TERMGRID_DATA_DIR": tmp, "TERMGRID_PORT": str(port)}
            process = subprocess.Popen(
                [frozen] if frozen else [SERVER_PYTHON, "-m", "termgrid.service"],
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.addCleanup(lambda: process.poll() is None and process.kill())
            base = f"http://127.0.0.1:{port}"
            origin = {"Origin": base}

            def request(path, payload=None, headers=None, method=None):
                body = None if payload is None else json.dumps(payload).encode()
                req = urllib.request.Request(
                    base + path,
                    data=body,
                    method=method,
                    headers={"Content-Type": "application/json"} | (headers or {}),
                )
                return json.load(urllib.request.urlopen(req, timeout=2))

            try:
                deadline = time.monotonic() + 15
                while True:
                    try:
                        bootstrap = request("/api/bootstrap")
                        break
                    except OSError:
                        if time.monotonic() > deadline:
                            self.fail("server did not start")
                        time.sleep(0.1)
                auth = origin | {"X-Termgrid-Token": bootstrap["sessionToken"]}
                request("/api/panes/test/start", {}, auth)
                ticket = request("/api/ws-ticket", {"paneId": "test"}, auth)["ticket"]
                second_ticket = request("/api/ws-ticket", {"paneId": "test"}, auth)["ticket"]

                async def exchange():
                    async with websockets.connect(
                        f"ws://127.0.0.1:{port}/ws/term/test?ticket={ticket}", origin=base
                    ) as ws:
                        while True:
                            message = await asyncio.wait_for(ws.recv(), 10)
                            if isinstance(message, str) and json.loads(message).get("inputOwner") is True:
                                break
                        async with websockets.connect(
                            f"ws://127.0.0.1:{port}/ws/term/test?ticket={second_ticket}", origin=base
                        ) as other:
                            self.assertEqual(json.loads(await asyncio.wait_for(other.recv(), 10)), {"inputOwner": False})
                        await ws.send(json.dumps({"resize": [90, 25]}))
                        await ws.send(b"echo TERMGRID_SERVER_CHECK\r")
                        output = b""
                        while b"TERMGRID_SERVER_CHECK" not in output:
                            message = await asyncio.wait_for(ws.recv(), 10)
                            if isinstance(message, bytes):
                                output += message
                            elif "exit" in json.loads(message):
                                raise AssertionError(f"Pane exited before output: {message}; output={output!r}")

                asyncio.run(exchange())
                request("/api/panes/short/start", {}, auth)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    panes = request("/api/bootstrap")["panes"]
                    if next(p for p in panes if p["id"] == "short")["status"] == "exited":
                        break
                    time.sleep(0.1)
                else:
                    self.fail("short-lived pane did not exit")
                short_ticket = request("/api/ws-ticket", {"paneId": "short"}, auth)["ticket"]

                async def replay_after_exit():
                    output = b""
                    async with websockets.connect(
                        f"ws://127.0.0.1:{port}/ws/term/short?ticket={short_ticket}", origin=base
                    ) as ws:
                        while True:
                            message = await asyncio.wait_for(ws.recv(), 10)
                            if isinstance(message, bytes):
                                output += message
                            elif "exit" in json.loads(message):
                                self.assertEqual(json.loads(message)["exit"], 0)
                                return output

                self.assertIn(b"TERMGRID_SHORT_REPLAY", asyncio.run(replay_after_exit()))
                token = json.loads((data / f".termgrid-control-{port}.json").read_text())["token"]
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    request("/api/control/stop", {}, {"X-Control-Token": token})
                self.assertEqual(refused.exception.code, 409)
                result = request("/api/control/stop?force=true", {}, {"X-Control-Token": token})
                self.assertTrue(result["ok"])
                self.assertEqual(process.wait(timeout=15), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stderr.close()
