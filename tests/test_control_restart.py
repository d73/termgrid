"""Regression coverage for profile ownership and shutdown wait."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import control
from backend.instance import Instance, Profile
from backend.instance_lock import InstanceBusy, InstanceLock
from tests._test_paths import TEMP


class StopLockTest(unittest.TestCase):
    def test_profile_lock_applies_across_ports(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            profile = Profile(Path(directory), Path(directory) / 'layout.jsonc', 'fixture')
            profile.data.mkdir(parents=True)
            lock = InstanceLock(profile.lock)
            try:
                with self.assertRaises(InstanceBusy):
                    InstanceLock(profile.lock)
            finally:
                lock.close()

    def test_profile_lookup_refuses_an_authenticated_instance_for_another_layout(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            profile = Profile(root, root / 'second.jsonc', 'fixture')
            current = Instance(profile.data / '.termgrid-control-8791.json', 8791,
                               root / 'first.jsonc', 'instance', 'fixture')
            with (patch('backend.instance.locked', return_value=True),
                  patch('backend.instance.live_records', return_value=[current]),
                  self.assertRaisesRegex(RuntimeError, 'first.jsonc.*second.jsonc')):
                profile.find()

    def test_stop_waits_for_final_service_unlock(self):
        current = Mock(record=Path("data/fixture/control.json"))
        with (patch.object(control, "lock_owner", return_value={"pid": 33}),
              patch.object(control, "locked", side_effect=[False, True, False, False]),
              patch.object(control.time, "sleep") as sleep):
            control.stop_instance(current, force=True)
        sleep.assert_called_once()

    def test_stop_waits_for_the_profile_lock_to_release(self):
        current = Mock()
        current.record = Path('fixture') / '.termgrid-control-8791.json'
        with (patch.object(control, 'lock_owner', return_value={}),
              patch.object(control, 'locked', side_effect=[True, False]),
              patch.object(control.time, 'sleep') as sleep):
            control.stop_instance(current, force=True)
        current.stop.assert_called_once_with(force=True)
        sleep.assert_called_once()
