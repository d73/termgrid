"""Regression coverage for the port-close / instance-lock shutdown race."""

import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

from backend import control
from backend.instance_lock import InstanceLock

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


class StopLockTest(unittest.TestCase):
    def test_data_directory_lock_applies_across_ports(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            data = Path(directory)
            lock = InstanceLock(data / control.DATA_LOCK_NAME)
            try:
                with (patch.object(control, "data_root", return_value=data),
                      patch.object(control, "listening", return_value=False)):
                    with self.assertRaisesRegex(RuntimeError, "data directory is already in use"):
                        control.instance_available(8792)
            finally:
                lock.close()

    def test_control_does_not_contact_other_layout_on_same_port_and_data(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            data = Path(directory)
            first = str(data / "first.jsonc")
            second = str(data / "second.jsonc")
            (data / ".termgrid-control-8791.json").write_text(json.dumps({"token": "fixture", "layoutPath": first}))
            with (patch.object(control, "data_root", return_value=data),
                  patch.dict(control.os.environ, {"TERMGRID_INSTANCE_CONFIG": second}),
                  patch.object(control.OPENER, "open") as contact):
                self.assertFalse(control.control_request(8791, "stop", force=True))
                contact.assert_not_called()

    def test_stop_waits_for_lock_after_port_closes(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            lock = InstanceLock(Path(directory) / control.DATA_LOCK_NAME)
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
