import threading
import unittest
from unittest.mock import Mock

from termgrid.panes import Pane


class ReaderThreadTests(unittest.TestCase):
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
        reader = threading.Thread(target=pane._reader, args=(process, Mock(), Mock(), screen))
        reader.start()
        reader.join(timeout=3)
        self.assertFalse(reader.is_alive())
        self.assertEqual(events[0][0], "feed")
        self.assertNotEqual(events[0][1], main_thread)
        self.assertEqual(events[0][2], b"text")
        self.assertEqual(events[1], ("schedule", "_publish"))
