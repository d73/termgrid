import unittest
from unittest.mock import Mock, call, patch

from backend.panes import CODEX_MIN_UPTIME, Pane, injection_delay, launches_codex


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

    def make_codex_pane(self, command=None, **definition):
        pane = Pane({"id": "x", "command": command or ["codex"]} | definition, None)
        pane.status = "running"
        pane.process = Mock()
        pane.started_at = 1000.0
        return pane

    def run_inject(self, pane, text, now, *, on_sleep=None):
        """Inject with a fake clock. Returns the list of sleeps."""
        clock = [now]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds
            if on_sleep:
                on_sleep(seconds)

        with (
            patch("backend.panes.time.monotonic", side_effect=lambda: clock[0]),
            patch("backend.panes.time.sleep", side_effect=sleep),
        ):
            pane.inject(text)
        return sleeps

    def test_recognizes_codex_entry_points(self):
        self.assertTrue(launches_codex(["C:/OpenAI/codex.exe"]))
        self.assertTrue(launches_codex(["C:/venv/python.exe", "C:/dChatroom/wrapper.py", "codex"]))
        self.assertFalse(launches_codex(["C:/venv/python.exe", "C:/dChatroom/wrapper.py", "claude"]))
        self.assertFalse(launches_codex(None))

    def test_codex_waits_out_the_first_five_seconds_then_pastes_pauses_and_sends_enter(self):
        pane = self.make_codex_pane()
        sleeps = self.run_inject(pane, "hello", 1002.0)
        self.assertEqual(sleeps, [CODEX_MIN_UPTIME - 2, 1.005])
        self.assertEqual(pane.process.write.call_args_list, [call("\x1b[200~hello\x1b[201~"), call("\r")])

    def test_old_codex_pane_pastes_at_once_and_pause_scales_and_caps(self):
        for length, pause in ((0, 1), (2000, 3), (50000, 9)):
            with self.subTest(length=length):
                pane = self.make_codex_pane()
                self.assertEqual(self.run_inject(pane, "x" * length, 2000.0), [pause])

    def test_inject_delay_override_applies_to_codex_too(self):
        pane = self.make_codex_pane(injectDelay=3)
        self.assertEqual(self.run_inject(pane, "hi", 2000.0), [3.002])

    def test_typing_holds_the_paste_until_the_user_stops(self):
        pane = self.make_codex_pane()
        pane.last_input = 1999.5
        sleeps = self.run_inject(pane, "hello", 2000.0)
        self.assertEqual(sleeps, [0.5, 1.005])

    def test_terminal_replies_are_not_typing_but_keystrokes_are(self):
        pane = self.make_codex_pane()
        pane.write("\x1b[1;1R")
        self.assertIsNone(pane.last_input)
        pane.write("a")
        self.assertIsNotNone(pane.last_input)

    def test_constant_typing_gives_up_without_pasting(self):
        pane = self.make_codex_pane()

        clock = [2000.0]
        pane.last_input = clock[0]

        def sleep(seconds):
            clock[0] += seconds
            pane.last_input = clock[0]

        with (
            patch("backend.panes.time.monotonic", side_effect=lambda: clock[0]),
            patch("backend.panes.time.sleep", side_effect=sleep),
            self.assertRaisesRegex(RuntimeError, "interactive input cancelled"),
        ):
            pane.inject("hello")
        pane.process.write.assert_not_called()

    def test_stopped_or_replaced_process_never_receives_enter(self):
        pane = self.make_codex_pane()
        old = pane.process
        new = Mock()
        with self.assertRaisesRegex(RuntimeError, "pane stopped during injection"):
            self.run_inject(pane, "old", 2000.0, on_sleep=lambda _: setattr(pane, "process", new))
        self.assertEqual(old.write.call_args_list, [call("\x1b[200~old\x1b[201~")])
        new.write.assert_not_called()

    def test_other_providers_keep_the_two_second_base(self):
        for command in (["python.exe", "wrapper.py", "claude", "--name", "codex"], ["my-codex-tool.exe"]):
            with self.subTest(command=command):
                pane = self.make_codex_pane(command)
                pane.started_at = 2000.0  # age is ignored for non-Codex panes
                self.assertAlmostEqual(self.run_inject(pane, "x" * 2951, 2000.0)[0], 4.951)

    def test_restart_while_waiting_never_pastes_into_the_new_session(self):
        pane = self.make_codex_pane()
        old, new = pane.process, Mock()
        pane.last_input = 2000.0  # forces a wait before the paste

        def restart(_):
            pane.process = new
            pane.started_at = 3000.0

        with self.assertRaisesRegex(RuntimeError, "pane stopped during injection"):
            self.run_inject(pane, "hello", 2000.0, on_sleep=restart)
        old.write.assert_not_called()
        new.write.assert_not_called()

    def test_zero_or_short_writes_fail_and_never_send_enter(self):
        for paste_count, enter_count in ((0, None), (3, None), (None, 0)):
            with self.subTest(paste_count=paste_count, enter_count=enter_count):
                pane = self.make_codex_pane()
                pane.process.write.side_effect = [
                    len("\x1b[200~hello\x1b[201~") if paste_count is None else paste_count, enter_count,
                ]
                with self.assertRaisesRegex(RuntimeError, "pane write was incomplete"):
                    self.run_inject(pane, "hello", 2000.0)
                self.assertEqual(pane.process.write.call_count, 1 if enter_count is None else 2)

    def test_non_ascii_prompts_need_the_full_utf8_byte_count(self):
        for prompt in ("café résumé", "日本語のメッセージ", "party 🎉🎉 ok", "mixed é日🎉 text"):
            paste = "\x1b[200~" + prompt + "\x1b[201~"
            with self.subTest(prompt=prompt):
                pane = self.make_codex_pane()
                pane.process.write.side_effect = lambda d: len(d.encode("utf-8"))
                self.run_inject(pane, prompt, 2000.0)
                self.assertEqual(pane.process.write.call_args_list, [call(paste), call("\r")])
                # A count in characters is wrong for pywinpty when text is not ASCII.
                pane = self.make_codex_pane()
                pane.process.write.side_effect = lambda d: len(d)
                with self.assertRaisesRegex(RuntimeError, "pane write was incomplete"):
                    self.run_inject(pane, prompt, 2000.0)

    def test_cafe_write_one_byte_short_never_sends_enter(self):
        paste = "\x1b[200~café\x1b[201~"
        full = len(paste.encode("utf-8"))
        self.assertEqual(full, len(paste) + 1)
        for count in (full - 1, len(paste), 0, full + 1):
            with self.subTest(count=count):
                pane = self.make_codex_pane()
                pane.process.write.side_effect = [count, 1]
                with self.assertRaisesRegex(RuntimeError, "pane write was incomplete"):
                    self.run_inject(pane, "café", 2000.0)
                self.assertEqual(pane.process.write.call_count, 1)

    def test_enter_short_write_fails_and_unreported_counts_are_not_checked(self):
        pane = self.make_codex_pane()
        pane.process.write.side_effect = [len("\x1b[200~é\x1b[201~".encode()), 0]
        with self.assertRaisesRegex(RuntimeError, "pane write was incomplete"):
            self.run_inject(pane, "é", 2000.0)
        pane = self.make_codex_pane()
        pane.process.write.side_effect = [None, None]
        self.run_inject(pane, "é", 2000.0)
        self.assertEqual(pane.process.write.call_count, 2)
