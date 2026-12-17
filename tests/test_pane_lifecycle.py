import unittest

from backend.pane_lifecycle import PaneLifecycle


class PaneLifecycleTests(unittest.TestCase):
    def test_restart_clears_failure_and_previous_exit(self):
        lifecycle = PaneLifecycle()
        lifecycle.running()
        lifecycle.exited(7)
        self.assertEqual((lifecycle.status, lifecycle.exit_code), ("exited", 7))
        lifecycle.failed("unavailable")
        self.assertEqual(lifecycle.start_error, "unavailable")
        lifecycle.starting()
        self.assertIsNone(lifecycle.start_error)
        lifecycle.running()
        self.assertEqual((lifecycle.status, lifecycle.exit_code), ("running", None))

    def test_late_exit_preserves_explicit_stop_and_team_shutdown(self):
        lifecycle = PaneLifecycle()
        lifecycle.running()
        lifecycle.begin_team_shutdown()
        lifecycle.stopped()
        lifecycle.exited(1)
        self.assertEqual((lifecycle.status, lifecycle.exit_code), ("stopped", 1))
        self.assertTrue(lifecycle.team_stopping)
