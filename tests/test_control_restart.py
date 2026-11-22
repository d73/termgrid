"""Regression coverage for the port-close / instance-lock shutdown race."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from termgrid import control
from termgrid.instance_lock import InstanceLock

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


class StopLockTest(unittest.TestCase):
    def test_stop_waits_for_lock_after_port_closes(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            lock = InstanceLock(Path(directory) / ".termgrid-instance-8791.lock")
            sleeps = []

            def finish_cleanup(_seconds):
                sleeps.append(True)
                lock.close()

            with (
                patch.object(control, "data_root", return_value=Path(directory)),
                patch.object(control, "listening", side_effect=[True, False, False]),
                patch.object(control, "control_request", return_value=True),
                patch.object(control.time, "sleep", side_effect=finish_cleanup),
            ):
                control.stop(8791)
            self.assertEqual(len(sleeps), 1)


if __name__ == "__main__":
    unittest.main()
