"""Restart notices must last five seconds even when a timer wakes early."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend import restart_notice


class RestartNoticeTests(unittest.IsolatedAsyncioTestCase):
    async def test_early_wakeup_does_not_shorten_countdown(self):
        now = 0.0
        loop = SimpleNamespace(time=lambda: now, early=False)

        async def sleep(delay):
            nonlocal now
            now += delay
            if now == 5.0 and not loop.early:
                now -= 0.015
                loop.early = True

        with (patch.object(asyncio, "get_running_loop", return_value=loop),
              patch.object(asyncio, "sleep", sleep)):
            await restart_notice.countdown(SimpleNamespace(restart_clients=[]))
        self.assertGreaterEqual(now, 5.0)
