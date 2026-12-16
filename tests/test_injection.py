import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from backend.bridge import _injection_failure
from backend.panes import (
    CodexComposer,
    Pane,
    composer_contains_prompt,
    injection_delay,
    launches_codex,
)
from backend.screen_model import ScreenModel


class InjectionTests(unittest.TestCase):
    def test_shaded_codex_composer_after_startup_redraw(self):
        screen = ScreenModel(88, 55)
        composer = CodexComposer(screen)
        screen.feed(("\x1b[52;1H" + "─" * 88 + "\x1b[54;1H" + "─" * 88).encode())

        def redraw(text, column=3):
            screen.feed((
                "\x1b[51;1H\x1b[39;48;5;236m" + " " * 88
                + "\x1b[52;1H" + ("› " + text).ljust(88)
                + "\x1b[53;1H" + " " * 88
                + "\x1b[54;1H\x1b[0m\x1b[K  GPT-6.2-Astra medium"
                + f"\x1b[52;{column}H"
            ).encode())

        redraw("Ask Codex to do anything")
        self.assertEqual(composer.frame(), (("Ask Codex to do anything",), True))
        redraw("draft")
        self.assertEqual(composer.frame(), (("draft",), False))
        redraw("[Pasted Content 2,951 chars]", 31)
        rows, empty = composer.frame()
        self.assertFalse(empty)
        self.assertTrue(composer_contains_prompt(rows, "x" * 2951))
        redraw("")
        screen.feed(b"\x1b[55;1HEsc back\x1b[52;3H")
        self.assertIsNone(composer.frame())
        screen.feed(b"\x1b[55;1H\x1b[K\x1b[53;80H \x1b[52;3H")
        self.assertIsNone(composer.frame())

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


    def make_codex_pane(self, command=None):
        pane = Pane({"command": command or ["codex"], "ptyBridge": True}, None)
        pane.status = "running"
        pane.process = Mock()
        pane.process.write.side_effect = len
        display = SimpleNamespace(display=[], cursor=SimpleNamespace(x=2, y=1))
        screen = SimpleNamespace(lock=threading.Lock(), valid=True, cols=48, screen=SimpleNamespace(current=display))
        composer = pane._codex_composer = CodexComposer(screen)

        def show(*rows, cursor_x=2):
            display.display = ["─" * screen.cols, *(row.ljust(screen.cols) for row in rows), "─" * screen.cols]
            display.cursor.x = cursor_x

        show("›")
        return pane, composer, show

    def test_recognizes_codex_entry_points(self):
        self.assertTrue(launches_codex(["C:/OpenAI/codex.exe"]))
        self.assertTrue(launches_codex(["C:/venv/python.exe", "C:/dChatroom/wrapper.py", "codex"]))
        self.assertFalse(launches_codex(["C:/venv/python.exe", "C:/dChatroom/wrapper.py", "claude"]))

    def test_codex_cold_and_warm_wait_for_exact_paste_and_send_one_enter(self):
        pane, composer, show = self.make_codex_pane()
        prompt = "x" * 2951
        clock = 0

        def tick(seconds):
            nonlocal clock
            clock += seconds
            if not composer.cursor_requested:
                pane.write("\x1b[1;1R")
                self.assertFalse(composer.cursor_answered)
                composer.observe_output("\x1b[")
                composer.observe_output("6n")
                pane.write("\x1b[1;1R")
            elif pane.process.write.call_args == call("\x1b[200~" + prompt + "\x1b[201~"):
                show("› [Pasted Content 2,951 chars]")

        with (
            patch("backend.panes.time.monotonic", side_effect=lambda: clock),
            patch("backend.panes.time.sleep", side_effect=tick),
        ):
            pane.inject(prompt)
            show("› Ask Codex to do anything")
            pane.inject(prompt)
        self.assertEqual(
            pane.process.write.call_args_list,
            [call("\x1b[1;1R")] * 2 + [call("\x1b[200~" + prompt + "\x1b[201~"), call("\r")] * 2,
        )

    def test_architect_and_worker_terminal_fixtures_with_idle_and_busy_composers(self):
        for role in ("architect", "worker"):
            command = ["python.exe", "wrapper.py", "codex", "--name", role]
            self.assertTrue(launches_codex(command))
            for busy in (False, True):
                for size in (12, 3000):
                    with self.subTest(role=role, busy=busy, size=size):
                        pane, composer, show = self.make_codex_pane(command)
                        composer.cursor_answered = True
                        prompt = "x" * size
                        if busy:
                            show("Working")
                        clock = [0.0]

                        def tick(seconds):
                            clock[0] += seconds
                            if not busy:
                                if size == 3000:
                                    show("› [Pasted Content 3,000 chars]")
                                else:
                                    show("› " + prompt, cursor_x=2 + size)

                        with (
                            patch("backend.panes.time.monotonic", side_effect=lambda: clock[0]),
                            patch("backend.panes.time.sleep", side_effect=tick),
                        ):
                            if busy:
                                with self.assertRaises(RuntimeError) as failure:
                                    pane.inject(prompt)
                                self.assertEqual(_injection_failure(failure.exception)["reason"],
                                                 "composer_readiness_timeout")
                                pane.process.write.assert_not_called()
                            else:
                                pane.inject(prompt)
                                self.assertEqual(pane.process.write.call_args_list,
                                                 [call("\x1b[200~" + prompt + "\x1b[201~"), call("\r")])

    def test_cursor_confirms_trailing_spaces_and_literal_hint_before_enter(self):
        for prompt in ("hello ", "hello\n", "Ask Codex to do anything"):
            with self.subTest(prompt=prompt):
                pane, composer, show = self.make_codex_pane()
                composer.cursor_answered = True
                show("› Ask Codex to do anything")
                flattened = prompt.replace("\n", " ")
                clock = [0]

                def tick(seconds, show=show, text=flattened, pane=pane, clock=clock):
                    clock[0] += seconds
                    if clock[0] < .35:
                        self.assertEqual(pane.process.write.call_count, 1)
                        return
                    show("› " + text, cursor_x=2 + len(text))

                with (
                    patch("backend.panes.time.monotonic", side_effect=lambda clock=clock: clock[0]),
                    patch("backend.panes.time.sleep", side_effect=tick),
                ):
                    pane.inject(prompt)
                self.assertEqual(
                    pane.process.write.call_args_list,
                    [call("\x1b[200~" + flattened + "\x1b[201~"), call("\r")],
                )

    def test_unchanged_hint_and_missing_trailing_space_never_submit(self):
        for prompt, frame, cursor_x in (
            ("Ask Codex to do anything", "› Ask Codex to do anything", 2),
            ("hello ", "› hello", 7),
        ):
            with self.subTest(prompt=prompt):
                pane, composer, show = self.make_codex_pane()
                composer.cursor_answered = True
                show("› Ask Codex to do anything")
                clock = [0]

                def tick(seconds, show=show, frame=frame, cursor_x=cursor_x, clock=clock):
                    clock[0] += seconds
                    show(frame, cursor_x=cursor_x)

                with (
                    patch("backend.panes.time.monotonic", side_effect=lambda clock=clock: clock[0]),
                    patch("backend.panes.time.sleep", side_effect=tick),
                    patch("backend.panes.CODEX_PASTE_TIMEOUT", .5),
                    self.assertRaisesRegex(RuntimeError, "paste readiness timed out"),
                ):
                    pane.inject(prompt)
                pane.process.write.assert_called_once_with("\x1b[200~" + prompt + "\x1b[201~")

    def test_render_accounting_handles_wrapping_and_checks_the_literal_text(self):
        self.assertTrue(composer_contains_prompt(("test", "phrase"), "test phrase"))
        self.assertTrue(composer_contains_prompt(("a[Pasted Content 5", "chars] z"), "a12345 z"))
        self.assertFalse(composer_contains_prompt(("a[Pasted Content 5 chars] y",), "a12345 z"))
        self.assertFalse(composer_contains_prompt(("[Pasted Content 2,950 chars]",), "x" * 2951))

    def test_missing_composer_or_incomplete_paste_never_sends_enter(self):
        for gate_open in (False, True):
            with self.subTest(gate_open=gate_open):
                pane, composer, _ = self.make_codex_pane()
                composer.cursor_answered = gate_open
                with (
                    patch("backend.panes.CODEX_COMPOSER_TIMEOUT", .08),
                    patch("backend.panes.CODEX_PASTE_TIMEOUT", .08),
                    patch("backend.panes.time.sleep", side_effect=lambda _: None),
                    self.assertRaisesRegex(RuntimeError, "readiness timed out"),
                ):
                    pane.inject("hello")
                expected = [call("\x1b[200~hello\x1b[201~")] if gate_open else []
                self.assertEqual(pane.process.write.call_args_list, expected)

    def test_terminal_reply_can_progress_after_paste_but_typing_cancels_submission(self):
        pane, composer, _ = self.make_codex_pane()
        composer.cursor_answered = True

        def type_during_wait(_):
            pane.write("\x1b[1;1R")
            self.assertEqual(composer.input_revision, 0)
            pane.write("manual")

        with (
            patch("backend.panes.time.sleep", side_effect=type_during_wait),
            self.assertRaisesRegex(RuntimeError, "interactive input cancelled"),
        ):
            pane.inject("hello")
        self.assertEqual(
            pane.process.write.call_args_list,
            [call("\x1b[200~hello\x1b[201~"), call("\x1b[1;1R"), call("manual")],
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
        for gate_open in (False, True):
            with self.subTest(gate_open=gate_open):
                pane, composer, _ = self.make_codex_pane()
                composer.cursor_answered = gate_open
                old_process = pane.process
                new_process = Mock()
                with (
                    patch("backend.panes.time.sleep", side_effect=lambda _, pane=pane, new=new_process: setattr(pane, "process", new)),
                    self.assertRaisesRegex(RuntimeError, "pane stopped during injection"),
                ):
                    pane.inject("old")
                expected = [call("\x1b[200~old\x1b[201~")] if gate_open else []
                self.assertEqual(old_process.write.call_args_list, expected)
                new_process.write.assert_not_called()
