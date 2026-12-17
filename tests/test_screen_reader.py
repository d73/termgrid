import threading
import unittest
from unittest.mock import Mock

from backend.pane_session import PaneSession, TerminalBuffer
from backend.panes import Pane


class ReaderThreadTests(unittest.TestCase):
    def test_incomplete_session_cannot_start_background_threads(self):
        for resources in ((None, Mock(), Mock()), (Mock(), None, Mock()), (Mock(), Mock(), None)):
            session = PaneSession(*resources)
            with self.assertRaisesRegex(RuntimeError, "process, job and launch gate"):
                session.start(Mock(), Mock(), Mock(), None, None)
            self.assertIsNone(session.reader)
            self.assertIsNone(session.monitor)

    def test_missing_process_rejects_writes_and_ignores_resize(self):
        pane = Pane({"id": "test"}, Mock())
        pane.lifecycle.running()
        with self.assertRaisesRegex(RuntimeError, "not running"):
            pane.write("input")
        pane.resize(80, 24)
        self.assertIsNone(pane.last_input)

    def test_failed_process_and_socket_close_still_release_server_and_notify_exit(self):
        process, loop, exited = Mock(), Mock(), Mock()
        process.read.side_effect = EOFError()
        process.close.side_effect = OSError()
        process.fileobj.close.side_effect = OSError()
        session = PaneSession(process, Mock(), Mock())
        session.read(loop, Mock(), exited)
        process.close.assert_called_once_with(force=True)
        process.fileobj.close.assert_called_once()
        process._server.close.assert_called_once()
        loop.call_soon_threadsafe.assert_called_once_with(exited, process)

    def test_replay_is_bounded_and_isolated_per_launch(self):
        history = TerminalBuffer(limit=4)
        history.append(b"ab")
        history.append(b"cde")
        self.assertEqual(list(history), [b"cde"])
        self.assertEqual(history.append(b"abcdef"), b"cdef")
        self.assertEqual(list(history), [b"cdef"])
        self.assertIsNot(PaneSession().buffer, PaneSession().buffer)

    def test_screen_feed_runs_before_publish_on_reader_thread(self):
        events = []
        main_thread = threading.get_ident()
        loop = Mock()
        loop.call_soon_threadsafe.side_effect = lambda callback, *args: events.append(("schedule", callback.__name__))
        process = Mock()
        process.read.side_effect = ["text", EOFError()]
        process.fileobj = None
        process._server = None
        screen = Mock()
        screen.feed.side_effect = lambda data: events.append(("feed", threading.get_ident(), data))
        pane = Pane({"id": "test"}, loop)
        pane.session = PaneSession(process, Mock(), Mock(), screen=screen)
        reader = threading.Thread(target=pane.session.read, args=(loop, pane._publish, pane._exited))
        reader.start()
        reader.join(timeout=3)
        self.assertFalse(reader.is_alive())
        self.assertEqual(events[0][0], "feed")
        self.assertNotEqual(events[0][1], main_thread)
        self.assertEqual(events[0][2], b"text")
        self.assertEqual(events[1], ("schedule", "_publish"))
