import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from backend import rules_file_lookup
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import ROOT, TEMP


class RulesFileLookupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP))).resolve()
        self.profile = self.root / "config" / "R\u00e9sum\u00e9 & ^ %PATH% ! (A)" / "start.jsonc"
        self.profile.parent.mkdir(parents=True)
        self.enterContext(patch.object(rules_file_lookup, "app_root", return_value=self.root))

    def write_profile(self, **fields):
        body = {"workspaces": [{"workspace": "Room", "panes": []}], **fields}
        self.profile.write_text("// Isolated fixture\n" + json.dumps(body), encoding="utf-8")

    @property
    def rules_path(self):
        return self.profile.with_name("rules.txt")

    def invoke(self, *args):
        with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
            result = rules_file_lookup.main(["--config", str(self.profile), *args])
        return result, stdout.getvalue(), stderr.getvalue()

    def test_lookup_uses_selected_folder_and_leaves_content_validation_to_aichat(self):
        self.write_profile(template_file="not-installed-yet.jsonc", startup_cmd=["must-not-run.exe"])
        self.rules_path.write_bytes(b"\xff")
        files = sorted(self.root.rglob("*"))

        self.assertEqual((0, str(self.rules_path), ""), self.invoke())
        self.assertEqual(files, sorted(self.root.rglob("*")))

    def test_two_profiles_find_independent_files_and_absence_returns_empty(self):
        first = self.profile
        self.write_profile()
        self.rules_path.write_text("first", encoding="utf-8")
        second = first.parent.parent / "Other" / "start.jsonc"
        self.profile = second
        second.parent.mkdir()
        self.write_profile()
        self.assertEqual((0, "", ""), self.invoke())
        self.rules_path.write_text("second", encoding="utf-8")
        self.assertEqual((0, str(second.with_name("rules.txt")), ""), self.invoke())
        self.profile = first
        self.assertEqual((0, str(first.with_name("rules.txt")), ""), self.invoke())

    def test_output_file_is_utf8_and_empty_when_rules_are_absent(self):
        output = self.root / "lookup.out"
        self.write_profile()
        self.rules_path.touch()
        self.assertEqual((0, "", ""), self.invoke("--output", str(output)))
        self.assertEqual(str(self.rules_path).encode("utf-8"), output.read_bytes())
        self.rules_path.unlink()
        self.assertEqual((0, "", ""), self.invoke("--output", str(output)))
        self.assertEqual(b"", output.read_bytes())

    def test_legacy_field_has_migration_guidance_even_with_valid_default(self):
        output = self.root / "lookup.out"
        self.rules_path.touch()
        for value in ("old.txt", None):
            with self.subTest(value=value):
                self.write_profile(legacy_rules_file=value)
                result, stdout, stderr = self.invoke("--output", str(output))
                self.assertEqual((1, ""), (result, stdout))
                self.assertIn("start.jsonc:2:", stderr)
                self.assertIn("Place rules.txt beside the layout and remove the legacy_rules_file field.", stderr)
                self.assertEqual(stderr.rstrip(), output.read_text(encoding="utf-8"))
                with self.assertRaisesRegex(LayoutConfigError, "Place rules.txt beside the layout"):
                    load_layout(self.profile, root=self.root)

    def test_referenced_file_variable_is_not_a_legacy_setting(self):
        self.write_profile(custom_rules_file="other.txt", startup_cmd=["tool.exe", "${custom_rules_file}"])
        self.assertEqual((0, "", ""), self.invoke())
        self.assertEqual(load_layout(self.profile, root=ROOT).startup_cmd, ("tool.exe", "other.txt"))

    def test_directory_fails_lookup(self):
        self.write_profile()
        self.rules_path.mkdir()
        result, stdout, stderr = self.invoke()
        self.assertEqual((1, ""), (result, stdout))
        self.assertIn("rules.txt: expected a regular rules file", stderr)

    def test_read_access_error_fails_lookup(self):
        self.write_profile()
        self.rules_path.touch()
        with patch.object(rules_file_lookup.os, "open", side_effect=PermissionError("access denied")):
            result, stdout, stderr = self.invoke()
        self.assertEqual((1, ""), (result, stdout))
        self.assertIn("access denied", stderr)
