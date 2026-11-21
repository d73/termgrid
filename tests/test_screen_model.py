import unittest
from unittest.mock import patch

from termgrid.screen_model import ScreenModel


class MissingDependencyTests(unittest.TestCase):
    def test_missing_parser_returns_unknown(self):
        with patch("builtins.__import__", side_effect=ImportError("not installed")):
            model = ScreenModel()
        model.feed(b"test")
        self.assertEqual(model.snapshot(), {"type": "screen", "valid": False, "rows": []})


class ScreenModelTests(unittest.TestCase):
    def setUp(self):
        self.model = ScreenModel(cols=20, rows=6)
        if self.model.screen is None:
            self.skipTest("optional pyte dependency not installed")

    def test_cursor_rewrite_and_resize_report_visible_rows(self):
        self.assertFalse(self.model.snapshot()["valid"])
        self.model.feed(b"working")
        self.model.feed(b"\x1b[1;1Hidle\x1b[K")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "idle")
        self.model.resize(12, 4)
        snapshot = self.model.snapshot()
        self.assertEqual(len(snapshot["rows"]), 4)
        self.assertTrue(all(len(row) <= 12 for row in snapshot["rows"]))

    def test_1049_split_entry_fresh_screen_and_primary_cursor_restore(self):
        self.model.feed(b"AB\x1b[?10")
        self.model.feed(b"49hALT")
        self.assertTrue(self.model.snapshot()["valid"])
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "ALT")
        self.model.feed(b"\x1b[?1049lC")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "ABC")
        self.model.feed(b"\x1b[?1049h")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "")

    def test_47_retains_alternate_and_primary_cursor(self):
        self.model.feed(b"AB\x1b[?47halt")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "alt")
        self.model.feed(b"\x1b[?47lC")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "ABC")
        self.model.feed(b"\x1b[?47h")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "alt")

    def test_1047_clears_alternate_on_leave_and_resizes_both(self):
        self.model.feed(b"primary\x1b[?1047halt")
        self.model.resize(12, 4)
        self.assertEqual(len(self.model.snapshot()["rows"]), 4)
        self.model.feed(b"\x1b[?1047l")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "primary")
        self.model.feed(b"\x1b[?1047h")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "")
        self.assertTrue(all(len(row) <= 12 for row in self.model.snapshot()["rows"]))

    def test_unmatched_or_nested_modes_stay_unknown_until_reset(self):
        for sequence in (b"\x1b[?1049l", b"\x1b[?47h\x1b[?1049h"):
            self.model.feed(sequence)
            self.assertFalse(self.model.snapshot()["valid"])
            self.model.feed(b"\x1bcfresh")
            self.assertTrue(self.model.snapshot()["valid"])
            self.assertIn("fresh", self.model.snapshot()["rows"][0])
            self.model.feed(b"\x1bc")

    def test_combined_and_c1_modes_switch(self):
        self.model.feed(b"\x1b[?25;1049halt")
        self.assertEqual(self.model.snapshot()["rows"][0].strip(), "alt")
        self.model.feed(b"\x1b[?1049l")
        self.model.feed("\x9b?47h".encode())
        self.assertTrue(self.model.snapshot()["valid"])

    def test_invalid_dimensions_stay_unknown(self):
        self.model.feed(b"hello")
        self.model.resize(501, 1)
        self.model.feed(b"more")
        self.assertFalse(self.model.snapshot()["valid"])
