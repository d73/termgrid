"""Exercise the managed provider reader without launching a provider."""

import io
import queue
import threading
import unittest
from types import SimpleNamespace

from backend.agent_runtime.transport import Pipe


class BurstTests(unittest.TestCase):
    def start_reader(self):
        pipe = Pipe.__new__(Pipe)
        pipe.closed = threading.Event()
        pipe.dead = threading.Event()
        full = threading.Event()

        class Inbox(queue.Queue):
            def put(self, item, *args, **kwargs):
                if self.full():
                    full.set()
                return super().put(item, *args, **kwargs)

        pipe.inbox = Inbox(maxsize=256)
        data = b"".join(b'{"id":%d}\n' % i for i in range(600))
        pipe.process = SimpleNamespace(stdout=io.BytesIO(data))
        reader = threading.Thread(target=pipe._read, daemon=True)
        reader.start()
        self.addCleanup(reader.join, 2)
        self.addCleanup(pipe.closed.set)
        self.assertTrue(full.wait(2))
        return pipe, reader

    def test_burst_preserves_order_until_eof(self):
        pipe, reader = self.start_reader()
        for i in range(600):
            self.assertEqual(pipe.read(timeout=1), {"id": i})
        reader.join(2)
        self.assertFalse(reader.is_alive())
        with self.assertRaises(EOFError):
            pipe.read(timeout=0)

    def test_shutdown_releases_full_inbox(self):
        pipe, reader = self.start_reader()
        pipe.closed.set()
        reader.join(2)
        self.assertFalse(reader.is_alive())
