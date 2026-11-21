import unittest
from unittest.mock import Mock, patch

from termgrid.panes import Pane, injection_delay


class InjectionTests(unittest.TestCase):
    def test_delay_scales_and_caps_with_valid_base_extremes(self):
        for base, length, expected in (
            (2, 0, 2),
            (2, 5, 2.005),
            (2, 2676, 4.676),
            (2, 8000, 10),
            (0.5, 9000, 8.5),
            (10, 9000, 18),
        ):
            with self.subTest(base=base, length=length):
                self.assertAlmostEqual(injection_delay(base, length), expected)

    def test_default_and_configured_delays_precede_enter(self):
        for definition, delay in (({}, 2.005), ({"injectDelay": 1.25}, 1.255)):
            pane = Pane({"id": "x", "title": "X", "role": "cmd"} | definition, None)
            pane.process = Mock()
            pane.status = "running"

            def inspect_delay(seconds, delay=delay, pane=pane):
                self.assertEqual(seconds, delay)
                pane.process.write.assert_called_once_with("\x1b[200~hello\x1b[201~")

            with patch("termgrid.panes.time.sleep", side_effect=inspect_delay):
                pane.inject("hello")
            self.assertEqual(pane.process.write.call_args_list[1].args[0], "\r")

    def test_untrusted_control_characters_cannot_escape_paste(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, None)
        pane.process = Mock()
        pane.status = "running"
        with patch("termgrid.panes.time.sleep"):
            pane.inject("hello\x1b[201~\r\x03\x04\x9b\n\tworld")
        first = pane.process.write.call_args_list[0].args[0]
        self.assertEqual(first, "\x1b[200~hello [201~      world\x1b[201~")
        self.assertEqual(pane.process.write.call_args_list[1].args[0], "\r")

    def test_stopping_during_paste_never_sends_enter(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, None)
        pane.process = Mock()
        pane.status = "running"
        with patch("termgrid.panes.time.sleep", side_effect=lambda _: setattr(pane, "status", "stopped")):  # noqa: SIM117
            with self.assertRaises(RuntimeError):
                pane.inject("hello")
        self.assertEqual(pane.process.write.call_count, 1)
