"""Portable defaults are resolved at runtime without persisting machine paths."""

import json
import tempfile
import unittest
from pathlib import Path

from termgrid.default_panes import ensure_default_panes, resolve_portable_panes


class PortablePathsTests(unittest.TestCase):
    def test_defaults_move_and_use_bundled_python(self):
        with tempfile.TemporaryDirectory(dir=r"C:\Users\DL\Documents\Github\Temp") as tmp:
            path = Path(tmp) / "panes.json"
            old_root = Path(tmp) / "old" / "termgrid"
            new_root = Path(tmp) / "new" / "termgrid"
            ensure_default_panes(path, old_root, portable=True)
            saved = path.read_text(encoding="utf-8")
            self.assertNotIn(tmp, saved)
            panes = resolve_portable_panes(json.loads(saved), new_root)
            self.assertEqual(panes[1]["command"][0], str(new_root.resolve()) + "/_bootstrap/python.exe")
            self.assertEqual(panes[1]["cwd"], str(new_root.parent.resolve()))
            self.assertEqual(path.read_text(encoding="utf-8"), saved)

    def test_invalid_records_remain_for_normal_validation(self):
        self.assertEqual(resolve_portable_panes([None], Path.cwd()), [None])
