import unittest
from pathlib import Path
from unittest.mock import patch

from backend.chat_preload import preload_interface


class ChatPreloadTests(unittest.TestCase):
    def test_shared_assets_once_without_team_data(self):
        preload_interface.cache_clear()
        self.addCleanup(preload_interface.cache_clear)
        page = ('<script src="/static/chat.js?v=2"></script>' * 2
                + '<link href="/static/design/base.css">'
                + '<script src="/static/../profiles/private.js"></script>')
        with patch.object(Path, "read_text", return_value=page) as index, patch.object(
            Path, "read_bytes", side_effect=[OSError(), b"css"]
        ) as read:
            self.assertEqual(preload_interface(), 1)
            self.assertEqual(preload_interface(), 1)
            index.assert_called_once()
            self.assertEqual(read.call_count, 2)
