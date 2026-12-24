import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.chat_recovery import recover_chat
from backend.instance_lock import lock_owner, locked


SERVER = r"""
import ctypes, msvcrt, os, sys, time, _winapi
from backend.instance_lock import InstanceLock
from pathlib import Path
path = Path(sys.argv[1])
times = [ctypes.c_ulonglong() for _ in range(4)]
assert ctypes.windll.kernel32.GetProcessTimes(ctypes.c_void_p(-1), *map(ctypes.byref, times))
created = times[0].value
event = _winapi.CreateEventW(0, True, False, f"Local\\DTU-chat-{os.getpid()}-{created}")
lock = InstanceLock(path, record_owner=False)
handle = msvcrt.get_osfhandle(lock.file.fileno())
import json
lock.file.seek(1)
lock.file.write(json.dumps(dict(pid=os.getpid(), created=created, profile="alpha", lockHandle=handle)).encode())
lock.file.flush()
if sys.argv[2] == "graceful":
    _winapi.WaitForSingleObject(event, 30000)
else:
    time.sleep(30)
"""


class RecoveryTests(unittest.TestCase):
    def server(self, mode):
        lock = Path(self.enterContext(tempfile.TemporaryDirectory())) / "server.lock"
        child = subprocess.Popen([sys._base_executable, "-B", "-c", SERVER, str(lock), mode],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        for _ in range(100):
            if lock_owner(lock):
                return lock, child
            time.sleep(.05)
        self.fail("fixture did not take lock")

    def test_owner_identity_and_health_rechecked_before_stop(self):
        lock, child = self.server("graceful")
        recover_chat(lock, "alpha", lambda: False, lambda: False)
        self.assertIsNone(child.poll())  # still starting
        with patch("backend.chat_recovery.time.time", return_value=time.time() + 90):
            recover_chat(lock, "other", lambda: False, lambda: False)
            recover_chat(lock, "alpha", lambda: False, lambda: True)
            owner = lock_owner(lock)
            with patch("backend.chat_recovery.lock_owner", return_value=owner | dict(created=1)):
                recover_chat(lock, "alpha", lambda: False, lambda: False)
            checks = iter([False, True])
            recover_chat(lock, "alpha", lambda: next(checks), lambda: False)
            self.assertIsNone(child.poll())
            recover_chat(lock, "alpha", lambda: False, lambda: False)
        self.assertEqual(child.poll(), 0)
        self.assertFalse(locked(lock))

    def test_hung_owner_only(self):
        lock, child = self.server("stuck")
        with patch("backend.chat_recovery.time.time", return_value=time.time() + 90):
            recover_chat(lock, "alpha", lambda: False, lambda: False)
        self.assertEqual(child.poll(), 1)
        self.assertFalse(locked(lock))
