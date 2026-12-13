import unittest
from unittest.mock import Mock, call, patch

from backend.panes import Pane, injection_delay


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

            with patch("backend.panes.time.sleep", side_effect=inspect_delay):
                pane.inject("hello")
            self.assertEqual(pane.process.write.call_args_list[1].args[0], "\r")

    def test_untrusted_control_characters_cannot_escape_paste(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, None)
        pane.process = Mock()
        pane.status = "running"
        with patch("backend.panes.time.sleep"):
            pane.inject("hello\x1b[201~\r\x03\x04\x9b\n\tworld")
        first = pane.process.write.call_args_list[0].args[0]
        self.assertEqual(first, "\x1b[200~hello [201~      world\x1b[201~")
        self.assertEqual(pane.process.write.call_args_list[1].args[0], "\r")

    def test_stopping_during_paste_never_sends_enter(self):
        pane = Pane({"id": "x", "title": "X", "role": "cmd"}, None)
        pane.process = Mock()
        pane.status = "running"
        with patch("backend.panes.time.sleep", side_effect=lambda _: setattr(pane, "status", "stopped")):  # noqa: SIM117
            with self.assertRaises(RuntimeError):
                pane.inject("hello")
        self.assertEqual(pane.process.write.call_count, 1)


    def test_codex_first_delivery_uses_longer_default_for_each_process(self):
        for command in (
            ["C:/OpenAI/codex.exe"],
            ["C:/dChatroom/.venv/Scripts/python.exe", "C:/dChatroom/wrapper.py", "codex"],
        ):
            with self.subTest(command=command):
                pane = Pane({"command": command}, None)
                pane.status = "running"
                prompt = "x" * 2951
                with patch("backend.panes.time.sleep") as sleep:
                    for expected in ((7.951, 4.951), (7.951,)):
                        pane.process = Mock()
                        sleep.reset_mock()
                        for _ in expected:
                            pane.inject(prompt)
                        self.assertEqual(sleep.call_count, len(expected))
                        for slept, delay in zip(sleep.call_args_list, expected, strict=True):
                            self.assertAlmostEqual(slept.args[0], delay)
                        self.assertEqual(
                            pane.process.write.call_args_list,
                            [call("\x1b[200~" + prompt + "\x1b[201~"), call("\r")] * len(expected),
                        )

    def test_codex_override_and_other_providers_keep_original_delay(self):
        for definition, delay in (
            ({"command": ["codex"], "injectDelay": 1.25}, 4.201),
            ({"command": ["python.exe", "wrapper.py", "claude", "--name", "codex"]}, 4.951),
            ({"command": ["my-codex-tool.exe"]}, 4.951),
        ):
            with self.subTest(definition=definition):
                pane = Pane(definition, None)
                pane.process = Mock()
                pane.status = "running"
                with patch("backend.panes.time.sleep") as sleep:
                    pane.inject("x" * 2951)
                self.assertEqual(sleep.call_count, 1)
                self.assertAlmostEqual(sleep.call_args.args[0], delay)
                self.assertEqual(pane.process.write.call_count, 2)

    def test_replaced_process_never_receives_enter_for_the_old_paste(self):
        pane = Pane({"command": ["codex"]}, None)
        old_process = pane.process = Mock()
        new_process = Mock()
        pane.status = "running"
        with (
            patch("backend.panes.time.sleep", side_effect=lambda _: setattr(pane, "process", new_process)),
            self.assertRaisesRegex(RuntimeError, "pane stopped during injection"),
        ):
            pane.inject("old")
        old_process.write.assert_called_once_with("\x1b[200~old\x1b[201~")
        new_process.write.assert_not_called()
        with patch("backend.panes.time.sleep") as sleep:
            pane.inject("new")
        sleep.assert_called_once_with(5.003)
        self.assertEqual(new_process.write.call_args_list, [call("\x1b[200~new\x1b[201~"), call("\r")])
