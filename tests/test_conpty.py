"""Opt-in hidden ConPTY smoke test; never starts an agent."""

import asyncio
import ctypes
import os
import re
import sys
import tempfile
import unittest
from ctypes import wintypes
from pathlib import Path

from termgrid.panes import Pane

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


@unittest.skipUnless(os.environ.get("TERMGRID_TEST_CONPTY") == "1", "opt-in Windows ConPTY test")
class ConPTYTest(unittest.IsolatedAsyncioTestCase):
    async def test_job_close_unblocks_a_blocked_conpty_write(self):
        from termgrid.service import guarded_terminal_write

        pane = Pane(
            {
                "id": "blocked",
                "title": "Blocked",
                "role": "cmd",
                "command": [sys.executable, "-c", "import time; time.sleep(60)"],
                "cwd": os.environ["TEMP"],
            },
            asyncio.get_running_loop(),
        )
        pane.start()
        pane.owner = object()
        try:
            # The child never reads stdin; a payload exceeding pipe buffers should block.
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                await asyncio.wait_for(guarded_terminal_write(pane, pane.owner, "x" * (16 * 1024 * 1024), 0.5), 10)
            self.assertEqual(pane.status, "stopped")
            self.assertFalse(pane.input_gate.locked())
        finally:
            pane.job.close()
            if pane.reader:
                await asyncio.to_thread(pane.reader.join, 5)

    async def test_short_lived_command_output_is_drained_before_exit(self):
        pane = Pane(
            {
                "id": "short",
                "title": "Short",
                "role": "cmd",
                "command": [r"C:\Windows\System32\cmd.exe", "/Q", "/C", "echo", "TERMGRID_SHORT_OUTPUT"],
                "cwd": os.environ["TEMP"],
            },
            asyncio.get_running_loop(),
        )
        queue = asyncio.Queue(maxsize=512)
        pane.clients.add(queue)
        try:
            pane.start()

            async def drain():
                output = b""
                while True:
                    kind, value = await queue.get()
                    if kind == "bytes":
                        output += value
                    elif kind == "exit":
                        return output, value

            output, exit_code = await asyncio.wait_for(drain(), 15)
            self.assertIn(b"TERMGRID_SHORT_OUTPUT", output)
            self.assertEqual(exit_code, 0)
        finally:
            pane.stop()
            if pane.job:
                pane.job.close()
            if pane.reader:
                await asyncio.to_thread(pane.reader.join, 6)

    async def test_cmd_output_and_resize(self):
        pane = Pane(
            {
                "id": "test",
                "title": "Test",
                "role": "cmd",
                "command": [r"C:\Windows\System32\cmd.exe", "/Q", "/K"],
                "cwd": os.environ["TEMP"],
            },
            asyncio.get_running_loop(),
        )
        queue = asyncio.Queue(maxsize=512)
        pane.clients.add(queue)
        try:
            pane.start()
            pane.resize(90, 25)
            pane.write("echo TERMGRID_TERM=%TERM%\r")

            async def find_marker():
                data = b""
                while b"TERMGRID_TERM=xterm-256color" not in data:
                    kind, value = await queue.get()
                    if kind == "bytes":
                        data += value
                return data

            self.assertIn(b"TERMGRID_TERM=xterm-256color", await asyncio.wait_for(find_marker(), timeout=15))
        finally:
            pane.stop()
            for _ in range(70):
                if not pane.process or not pane.process.isalive():
                    break
                await asyncio.sleep(0.1)
            if pane.reader:
                await asyncio.to_thread(pane.reader.join, 2)
            self.assertFalse(pane.process and pane.process.isalive())

    async def test_job_close_terminates_descendant(self):
        root = TEMP
        with tempfile.TemporaryDirectory(prefix="termgrid-job-test-", dir=root) as tmp:
            script = Path(tmp) / "child.py"
            script.write_text(
                "import subprocess, sys, time\n"
                'p=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"])\n'
                'print("CHILD_PID="+str(p.pid), flush=True)\n'
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            pane = Pane(
                {"id": "test", "title": "Test", "role": "cmd", "command": [sys.executable, str(script)], "cwd": tmp},
                asyncio.get_running_loop(),
            )
            queue = asyncio.Queue(maxsize=512)
            pane.clients.add(queue)
            try:
                pane.start()

                async def child_pid():
                    data = b""
                    while True:
                        kind, value = await queue.get()
                        if kind == "bytes":
                            data += value
                            match = re.search(rb"CHILD_PID=(\d+)", data)
                            if match:
                                return int(match.group(1))

                pid = await asyncio.wait_for(child_pid(), 15)
                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel.WaitForSingleObject.restype = wintypes.DWORD
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x00100000, False, pid)
                self.assertTrue(handle)
                try:
                    pane.job.close()  # Equivalent to the OS closing the server's job handle on crash.
                    self.assertEqual(await asyncio.to_thread(kernel.WaitForSingleObject, handle, 10000), 0)
                finally:
                    kernel.CloseHandle(handle)
            finally:
                pane.stop()
                if pane.job:
                    pane.job.close()
                if pane.reader:
                    await asyncio.to_thread(pane.reader.join, 6)
