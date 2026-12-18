"""Regression coverage for profile ownership and shutdown wait."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import control
from backend.instance import Instance, Profile
from backend.instance_lock import InstanceBusy, InstanceLock, service_lock, service_lock_path
from tests._test_paths import TEMP


class StopLockTest(unittest.TestCase):
    def test_previous_installation_can_be_stopped_and_blocks_duplicate_start(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            root = Path(directory)
            profile = Profile(root, root / 'layout.jsonc', 'fixture')
            old = root / 'data' / 'fixture'
            old.mkdir(parents=True)
            current = Mock(layout=profile.layout)
            lock = InstanceLock(old / profile.lock.name)
            try:
                with patch('backend.instance.live_records', return_value=[current]) as records:
                    self.assertIs(profile.find(), current)
                    self.assertEqual(records.call_args.args[0], old)
                with self.assertRaises(InstanceBusy), service_lock(root):
                    self.fail('Started alongside a previous installation')
            finally:
                lock.close()
            with service_lock(root):
                self.assertEqual(service_lock_path(root), root / 'logs/runtime/.termgrid-service.lock')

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

    def test_restart_requests_countdown_and_allows_time_for_it(self):
        current = Instance(Path("fixture"), 8791, Path("layout"), "instance", "fixture")
        profile = Mock()
        profile.find.return_value = current
        with (patch.object(control, "operation_lock"),
              patch.object(control, "start_instance") as start,
              patch.object(control, "lock_owner", return_value={}),
              patch.object(control, "locked", return_value=False),
              patch("backend.instance.OPENER.open") as send):
            send.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
            control.restart(profile, force=True)
        request = send.call_args.args[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.selector, "/api/control/stop?force=true&restarting=true")
        self.assertGreater(send.call_args.kwargs["timeout"], 5)
        start.assert_called_once_with(profile, preferred=8791)

    def test_stop_waits_for_final_service_unlock(self):
        current = Mock(record=Path("logs/runtime/fixture/control.json"))
        with (patch.object(control, "lock_owner", return_value={"pid": 33}) as owner,
              patch.object(control, "locked", side_effect=[False, True, False, False]),
              patch.object(control.time, "sleep") as sleep):
            control.stop_instance(current, force=True)
        self.assertEqual(owner.call_args_list[0].args[0], service_lock_path(Path(".")))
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
