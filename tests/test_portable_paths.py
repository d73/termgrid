"""Portable defaults are resolved at runtime without persisting machine paths."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import control
from backend.default_panes import ensure_default_panes, resolve_portable_panes

if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP


class PortablePathsTests(unittest.TestCase):
    def test_defaults_move_and_use_bundled_python(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as tmp:
            path = Path(tmp) / "panes.json"
            old_root = Path(tmp) / "old" / "termgrid"
            new_root = Path(tmp) / "new" / "termgrid"
            ensure_default_panes(path, old_root, portable=True)
            saved = path.read_text(encoding="utf-8")
            self.assertNotIn(tmp, saved)
            self.assertEqual(json.loads(saved), [])
            definitions = [
                {'command': ['${SYSTEMROOT}/System32/cmd.exe'], 'cwd': '${WORKSPACE}'},
                {'command': ['${APP}/_bootstrap/python.exe'], 'cwd': '${APP}/chat'},
            ]
            panes = resolve_portable_panes(definitions, new_root)
            self.assertEqual(panes[1]["command"][0], str(new_root.resolve() / "_bootstrap" / "python.exe"))
            agent_root = (new_root / "chat").resolve()
            self.assertEqual(panes[1]["cwd"], str(agent_root))
            self.assertEqual((Path(panes[1]["cwd"]) / "relative-project").resolve(), agent_root / "relative-project")
            self.assertEqual(panes[0]["cwd"], str(new_root.parent.resolve()))
            self.assertEqual(panes[0]["command"][0], os.path.normpath(panes[0]["command"][0]))
            self.assertEqual(path.read_text(encoding="utf-8"), saved)

    def test_invalid_records_remain_for_normal_validation(self):
        self.assertEqual(resolve_portable_panes([None], Path.cwd()), [None])

    def test_missing_frozen_service_error_names_the_executable(self):
        with (
            patch.object(control, "listening", return_value=False),
            patch.object(control.sys, "frozen", True, create=True),
            patch.object(Path, "is_file", return_value=False),
            self.assertRaises(RuntimeError) as error,
        ):
            control.start(18799)
        self.assertIn(str(Path(control.sys.executable).with_name("termgrid-service.exe")), str(error.exception))
        self.assertIn("E_RUNTIME_MISSING", str(error.exception))
