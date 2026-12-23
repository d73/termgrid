import ctypes
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.chat_recovery import offer_stop
from backend.instance_lock import InstanceLock


class RecoveryTests(unittest.TestCase):
    def test_confirm_only_for_original_unready_process(self):
        lock = Path(self.enterContext(tempfile.TemporaryDirectory())) / "server.lock"
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        times = [ctypes.c_ulonglong() for _ in range(4)]
        self.assertTrue(ctypes.windll.kernel32.GetProcessTimes(
            ctypes.c_void_p(int(child._handle)), *map(ctypes.byref, times)))
        env = dict(DTU_CHAT_TEAM="test", DTU_CHAT_ID="alpha")
        owner = dict(pid=child.pid, profile="alpha", created=times[0].value)
        with patch.object(ctypes.windll.user32, "MessageBoxW", return_value=7) as prompt:
            with closing(InstanceLock(lock, owner | dict(created=1))):
                offer_stop(lock, env, lambda: False)
                prompt.assert_not_called()
            with closing(InstanceLock(lock, owner)):
                offer_stop(lock, env, lambda: False)
                prompt.assert_called_once()
                prompt.return_value = 6
                with self.assertRaisesRegex(RuntimeError, "recovered"):
                    offer_stop(lock, env, lambda: True)
                self.assertIsNone(child.poll())
                with self.assertRaisesRegex(RuntimeError, "Stopped aiChat"):
                    offer_stop(lock, env, lambda: False)
                self.assertEqual(child.poll(), 1)
