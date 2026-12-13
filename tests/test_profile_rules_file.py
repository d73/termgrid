import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from backend import rules_file_lookup
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import TEMP


class RulesFileLookupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP))).resolve()
        config = self.root / "config"
        config.mkdir()
        (config / "default.template.jsonc").write_text(
            '{"min_port": 8792, "max_port": 8792, "settings": {}, "pane_templates": {}}',
            encoding="utf-8",
        )
        self.profile = config / "3-AI" / "start.jsonc"
        self.profile.parent.mkdir()
        self.enterContext(patch.object(rules_file_lookup, "app_root", return_value=self.root))

    def write_profile(self, **fields):
        body = {"workspaces": [{"workspace": "Room", "panes": []}], **fields}
        self.profile.write_text("// Isolated fixture\n" + json.dumps(body), encoding="utf-8")

    def invoke(self, *args):
        with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
            result = rules_file_lookup.main(["--config", str(self.profile), *args])
        return result, stdout.getvalue(), stderr.getvalue()

    def test_relative_path_uses_selected_profile_and_preserves_literal_characters(self):
        self.write_profile(template_file="not-installed-yet.jsonc", dchatroom_rules_file="R\u00e9sum\u00e9 & ^ %PATH% ! (A)/rules.txt",
                           startup_cmd=["must-not-run.exe"])
        files = sorted(self.root.rglob("*"))

        result, stdout, stderr = self.invoke()

        expected = self.profile.parent / "R\u00e9sum\u00e9 & ^ %PATH% ! (A)" / "rules.txt"
        self.assertEqual((0, str(expected), ""), (result, stdout, stderr))
        self.assertEqual(files, sorted(self.root.rglob("*")))

    def test_selected_profiles_resolve_independent_files_and_omission_is_empty(self):
        first = self.profile
        self.write_profile(dchatroom_rules_file="first.txt")
        self.profile = first.parent.parent / "Other" / "start.jsonc"
        self.profile.parent.mkdir()
        self.write_profile(dchatroom_rules_file="second.txt")
        self.assertEqual((0, str(self.profile.parent / "second.txt"), ""), self.invoke())
        self.write_profile()
        self.assertEqual((0, "", ""), self.invoke())
        self.profile = first
        self.assertEqual((0, str(first.parent / "first.txt"), ""), self.invoke())

    def test_expand_path_using_selected_catalog_without_resolving_panes(self):
        (self.profile.parent / "catalog.jsonc").write_text(json.dumps({
            "variables": {"RULES": "rules folder"},
            "pane_templates": {"fixture": {"executable": "not-installed-yet.exe"}},
        }), encoding="utf-8")
        self.write_profile(template_file="catalog.jsonc", dchatroom_rules_file="${RULES}/rules.txt",
                           workspaces=[{"workspace": "Room", "panes": ["fixture"]}])
        self.assertEqual((0, str(self.profile.parent / "rules folder" / "rules.txt"), ""), self.invoke())

    def test_output_file_is_utf8_and_empty_when_field_is_omitted(self):
        output = self.root / "lookup.out"
        rules_path = self.root / "r\u00e8gles.txt"
        self.write_profile(dchatroom_rules_file=str(rules_path))
        self.assertEqual((0, "", ""), self.invoke("--output", str(output)))
        self.assertEqual(str(rules_path).encode("utf-8"), output.read_bytes())
        self.write_profile()
        self.assertEqual((0, "", ""), self.invoke("--output", str(output)))
        self.assertEqual(b"", output.read_bytes())

    def test_invalid_path_fails_lookup_and_writes_diagnostics(self):
        output = self.root / "lookup.out"
        for value in (None, False, [], "", "  ", "rules\n.txt"):
            with self.subTest(value=value):
                self.write_profile(dchatroom_rules_file=value)
                result, stdout, stderr = self.invoke("--output", str(output))
                self.assertEqual((1, ""), (result, stdout))
                self.assertIn("dchatroom_rules_file:", stderr)
                self.assertIn("dchatroom_rules_file:", output.read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "requires Windows path semantics")
    def test_drive_or_root_relative_path_is_rejected(self):
        for path in ("C:rules.txt", "/rules.txt"):
            with self.subTest(path=path):
                self.write_profile(dchatroom_rules_file=path)
                with self.assertRaisesRegex(LayoutConfigError, "relative to the profile"):
                    load_layout(self.profile, root=self.root)
