"""Opt-in hidden server/real ConPTY test on an isolated data directory and port."""

import asyncio
import ctypes
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path

if __package__:
    from ._test_paths import TEMP
    from .layout_fixture import isolated_app, write_pane_layout
else:
    from _test_paths import TEMP
    from layout_fixture import isolated_app, write_pane_layout

SERVER_PYTHON = (
    str(Path(sys.executable).with_name("pythonw.exe"))
    if os.environ.get("TERMGRID_TEST_PYTHONW") == "1"
    else sys.executable
)


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_CONPTY") == "1", "opt-in Windows ConPTY test")
class ServerIntegrationTest(unittest.TestCase):
    def test_connection_reset_during_cleanup_does_not_strand_server(self):
        self._check_connection_reset(force_proactor=True)

    def test_default_windows_loop_avoids_proactor_reset_path(self):
        self._check_connection_reset(force_proactor=False)

    def _check_connection_reset(self, force_proactor):
        # Reproduce the WinError 10054 in the user's log: on Windows, the
        # Proactor transport can fail before detaching from asyncio.Server.
        with tempfile.TemporaryDirectory(prefix='termgrid-reset-', dir=TEMP) as tmp:
            app = isolated_app(Path(tmp))
            data = app / 'logs' / 'runtime' / 'generic'
            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            layout = write_pane_layout(Path(tmp), port=port)
            marker = Path(tmp) / 'reset-injected'
            code = '''
import os, socket
from pathlib import Path
port = int(os.environ['TERMGRID_PORT'])
marker = Path(os.environ['TERMGRID_RESET_MARKER'])
original = socket.socket.shutdown
def reset_once(sock, how):
    try:
        matches = sock.getsockname()[1] == port
    except (OSError, IndexError, TypeError):
        matches = False
    if matches and not marker.exists():
        marker.write_text('injected')
        raise ConnectionResetError(10054, 'injected reset')
    return original(sock, how)
socket.socket.shutdown = reset_once
if os.environ['TERMGRID_FORCE_PROACTOR'] == '1':
    import uvicorn
    original_config = uvicorn.Config
    def proactor_config(*args, **kwargs):
        kwargs['loop'] = 'asyncio'
        return original_config(*args, **kwargs)
    uvicorn.Config = proactor_config
from backend.service import main
main()
'''
            env = os.environ | {'TERMGRID_PORT': str(port), 'TERMGRID_INSTANCE_CONFIG': str(layout),
                                'TERMGRID_RESET_MARKER': str(marker),
                                'TERMGRID_FORCE_PROACTOR': '1' if force_proactor else '0'}
            process = subprocess.Popen([SERVER_PYTHON, '-c', code], cwd=app, env=env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            base = f'http://127.0.0.1:{port}'
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    try:
                        request = urllib.request.Request(base + '/api/health', headers={'Connection': 'close'})
                        urllib.request.urlopen(request, timeout=1).close()
                        if marker.exists() or not force_proactor:
                            break
                    except OSError:
                        if process.poll() is not None:
                            self.fail('server exited during startup')
                    time.sleep(0.1)
                if force_proactor:
                    self.assertTrue(marker.exists(), 'reset was not injected')
                else:
                    # Abruptly reset a real client connection before shutdown.
                    with socket.create_connection(('127.0.0.1', port), timeout=2) as client:
                        client.sendall(b'GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('hh', 1, 0))
                    time.sleep(0.2)
                    self.assertFalse(marker.exists(), 'server used the Proactor reset path')
                control = json.loads((data / f'.termgrid-control-{port}.json').read_text())['token']
                request = urllib.request.Request(base + '/api/control/stop?force=true', data=b'{}',
                    headers={'X-Control-Token': control, 'Content-Type': 'application/json'}, method='POST')
                urllib.request.urlopen(request, timeout=2).close()
                self.assertEqual(process.wait(timeout=12), 0, 'server did not finish shutdown after reset')
                from backend.instance_lock import InstanceLock
                from backend.paths import DATA_LOCK_NAME
                lock = InstanceLock(data / DATA_LOCK_NAME)
                lock.close()
                with socket.socket() as probe:
                    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    probe.bind(('127.0.0.1', port))
                clean_env = {key: value for key, value in env.items() if key != 'TERMGRID_RESET_MARKER'}
                replacement = subprocess.Popen([SERVER_PYTHON, '-m', 'backend.service'], cwd=app,
                    env=clean_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        try:
                            urllib.request.urlopen(base + '/api/health', timeout=1).close()
                            break
                        except OSError:
                            if replacement.poll() is not None:
                                self.fail('replacement server exited during startup')
                            time.sleep(0.1)
                    else:
                        self.fail('replacement server did not start')
                    token = json.loads((data / f'.termgrid-control-{port}.json').read_text())['token']
                    request = urllib.request.Request(base + '/api/control/stop?force=true', data=b'{}',
                        headers={'X-Control-Token': token, 'Content-Type': 'application/json'}, method='POST')
                    urllib.request.urlopen(request, timeout=2).close()
                    self.assertEqual(replacement.wait(timeout=12), 0)
                finally:
                    if replacement.poll() is None:
                        replacement.kill()
                        replacement.wait(timeout=5)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)

    def test_invalid_config_stops_before_starting_the_hidden_server(self):
        with tempfile.TemporaryDirectory(prefix="termgrid-start-fail-", dir=TEMP) as tmp:
            directory = Path(tmp)
            app = isolated_app(directory)
            config = directory / "broken.jsonc"
            config.write_text("{invalid", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "backend.control", "start", "--config", str(config)],
                cwd=app,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=25,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn(str(config), result.stderr.decode(errors="replace"))
            self.assertFalse(list((app / "logs").rglob(".termgrid-control-*.json")))

    def test_crash_releases_lock_and_replaces_stale_control_file(self):
        with tempfile.TemporaryDirectory(prefix="termgrid-restart-test-", dir=TEMP) as tmp:
            app = isolated_app(Path(tmp))
            marker = Path(tmp) / "child.pid"
            script = Path(tmp) / "tree.py"
            script.write_text(
                "import subprocess,sys,time,pathlib\n"
                'p=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])\n'
                "pathlib.Path(sys.argv[1]).write_text(str(p.pid))\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            layout = write_pane_layout(Path(tmp), [{
                "id": "tree", "title": "Tree", "role": "custom",
                "command": [sys.executable, str(script), str(marker)], "cwd": tmp,
            }], port=port)
            env = os.environ | {"TERMGRID_INSTANCE_CONFIG": str(layout)}
            base = f"http://127.0.0.1:{port}"
            path = app / "logs" / "runtime" / "generic" / f".termgrid-control-{port}.json"
            children = []

            def start():
                child = subprocess.Popen(
                    [SERVER_PYTHON, "-m", "backend.service"],
                    cwd=app,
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
            frozen = os.environ.get("TERMGRID_TEST_FROZEN_EXE")
            if frozen:
                portable_service = Path(frozen).resolve()
                app = Path(tmp) / "portable"
                shutil.copytree(portable_service.parent, app, ignore=shutil.ignore_patterns('data', 'logs'))
                frozen = str(app / portable_service.name)
            else:
                app = isolated_app(Path(tmp))
            data = app / 'logs' / 'runtime' / 'generic'
            cmd = os.environ['COMSPEC']
            layout = write_pane_layout(Path(tmp), [
                {"id": "test", "title": "Test", "command": [cmd, "/Q", "/K"], "cwd": tmp},
                {"id": "adjacent", "title": "Adjacent", "command": [cmd, "/Q", "/K"], "cwd": tmp},
                {"id": "short", "title": "Short", "command": [cmd, "/Q", "/C", "echo", "TERMGRID_SHORT_REPLAY"],
                 "cwd": tmp},
            ], port=port)
            env = os.environ | {"TERMGRID_INSTANCE_CONFIG": str(layout)}
            process = subprocess.Popen(
                [frozen, "--config", str(layout)] if frozen else [SERVER_PYTHON, "-m", "backend.service"],
                cwd=app,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.addCleanup(lambda: process.poll() is None and process.kill())
            base = f"http://127.0.0.1:{port}"
            origin = {"Origin": base}

            def request(path, payload=None, headers=None, method=None, timeout=2):
                body = None if payload is None else json.dumps(payload).encode()
                req = urllib.request.Request(
                    base + path,
                    data=body,
                    method=method,
                    headers={"Content-Type": "application/json"} | (headers or {}),
                )
                return json.load(urllib.request.urlopen(req, timeout=timeout))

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
                request("/api/panes/adjacent/start", {}, auth)
                control = json.loads((data / f".termgrid-control-{port}.json").read_text())
                control_headers = {"X-Control-Token": control["token"]}
                session_path = "/api/control/panes/test"
                adjacent_path = "/api/control/panes/adjacent"
                original = request(session_path, headers=control_headers)
                adjacent = request(adjacent_path, headers=control_headers)
                self.assertEqual(original["instanceId"], control["instanceId"])
                self.assertTrue(original["running"] and adjacent["running"])
                (app / "logs" / "generic" / "diagnostics.jsonl").mkdir(parents=True, exist_ok=True)
                with self.assertRaises(urllib.error.HTTPError) as unavailable:
                    request("/api/diagnostics", {
                        "event": "renderer_startup", "timestamp": "2026-11-30T00:14:00.000Z",
                        "pageId": "0123456789abcdef", "paneCount": 3,
                    }, auth)
                self.assertEqual(unavailable.exception.code, 503)
                self.assertEqual(request("/api/health"), {"ok": True, "app": "termgrid"})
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
                        await ws.send(
                            b"echo session=%TERMGRID_INSTANCE_ID%/%TERMGRID_PANE_ID%/%TERMGRID_SESSION_GENERATION%\r"
                        )
                        identity = f"session={original['instanceId']}/test/{original['sessionGeneration']}".encode()
                        output = b""
                        while identity not in output:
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
                expected = {key: original[key] for key in ("instanceId", "sessionGeneration")}
                self.assertEqual(request(session_path + "/stop", expected, control_headers, timeout=15),
                                 {"outcome": "stopped"})
                self.assertFalse(request(session_path, headers=control_headers)["running"])
                self.assertEqual(request(session_path + "/stop", expected, control_headers),
                                 {"outcome": "already_exited"})
                self.assertEqual(request(adjacent_path, headers=control_headers), adjacent)
                request("/api/panes/test/start", {}, auth)
                replacement = request(session_path, headers=control_headers)
                self.assertNotEqual(replacement["sessionGeneration"], original["sessionGeneration"])
                with self.assertRaises(urllib.error.HTTPError) as stale:
                    request(session_path + "/stop", expected, control_headers)
                self.assertEqual(stale.exception.code, 409)
                self.assertEqual(request(session_path, headers=control_headers), replacement)
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    request("/api/control/stop", {}, control_headers)
                self.assertEqual(refused.exception.code, 409)
                result = request("/api/control/stop?force=true", {}, control_headers)
                self.assertTrue(result["ok"])
                self.assertEqual(process.wait(timeout=15), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                process.stderr.close()
