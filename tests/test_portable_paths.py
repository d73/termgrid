"""Portable recipes resolve relative to the current program directory."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import control
from backend.instance import Profile
from backend.layout_config import load_layout
from tests._test_paths import TEMP


class PortablePathsTests(unittest.TestCase):
    def test_portable_layout_relocates_recipe_without_writing_absolute_paths(self):
        with TemporaryDirectory(dir=TEMP) as directory:
            original = Path(directory) / "old"
            moved = Path(directory) / "new"
            (original / "bin").mkdir(parents=True)
            (original / "bin" / "child.exe").touch()
            (original / "working").mkdir()
            path = original / "generic.json"
            layout = json.dumps({"profile": "generic", "template_file": "templates.jsonc",
                                 "workspaces": [{"workspace": "One", "panes": ["child"]}]})
            path.write_text(layout, encoding="utf-8")
            (original / "templates.jsonc").write_text(json.dumps({
                "pane_templates": {"child": {"executable": "${APP}/bin/child.exe", "cwd": "${APP}/working"}}
            }), encoding="utf-8")
            original.rename(moved)
            result = load_layout(moved / path.name, root=moved, defaults={
                "min_port": 8791, "max_port": 8800, "settings": {},
            })
            self.assertEqual([str(moved / "bin" / "child.exe")], result.panes[0]["command"])
            self.assertEqual(str(moved / "working"), result.panes[0]["cwd"])
            self.assertEqual(layout, (moved / path.name).read_text(encoding="utf-8"))

    def test_missing_frozen_service_error_names_the_executable(self):
        with (TemporaryDirectory(dir=TEMP) as directory,
            patch.object(Profile, 'find', return_value=None),
            patch.object(control.sys, "frozen", True, create=True),
            patch.object(Path, "is_file", return_value=False),
            self.assertRaises(RuntimeError) as error,
        ):
            root = Path(directory)
            control.start_instance(Profile(root, root / 'default.jsonc', 'default'))
        self.assertIn(str(Path(control.sys.executable).with_name("termgrid-service.exe")), str(error.exception))
        self.assertIn("E_RUNTIME_MISSING", str(error.exception))
