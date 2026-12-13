import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import service, startup_hook
from backend.instance import Profile, START_TIMEOUT
from backend.layout_config import LayoutConfigError, load_layout
from tests._test_paths import TEMP


class ProfileRulesFileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP))).resolve()
        self.layout = self.root / "profiles" / "room.jsonc"
        self.layout.parent.mkdir()
        (self.layout.parent / "templates.jsonc").write_text('{"pane_templates": {}}', encoding="utf-8")
        self.profile = {
            "template_file": "templates.jsonc",
            "dchatroom_install_dir": "dChatroom",
            "dchatroom_data_dir": "room data",
            "workspaces": [{"workspace": "Room", "panes": []}],
        }

    def load(self):
        self.layout.write_text(json.dumps(self.profile), encoding="utf-8")
        return load_layout(self.layout, root=self.root, defaults={})

    def test_relative_rules_path_is_based_on_profile_directory(self):
        self.profile.update(dchatroom_rules_file="rules folder/rules.txt")

        self.assertEqual(self.layout.parent / "rules folder" / "rules.txt", self.load().dchatroom_rules_file)

    def test_absolute_rules_path_is_used_directly(self):
        rules_file = self.root / "rules.txt"
        self.profile.update(dchatroom_rules_file=str(rules_file))

        self.assertEqual(rules_file, self.load().dchatroom_rules_file)

    def test_rules_path_must_be_nonempty_text(self):
        for value in (None, False, [], "", "  ", "rules\n.txt"):
            with self.subTest(value=value):
                self.profile.update(dchatroom_rules_file=value)
                with self.assertRaisesRegex(LayoutConfigError, "dchatroom_rules_file:"):
                    self.load()

    @unittest.skipUnless(os.name == "nt", "requires Windows path semantics")
    def test_ambiguous_windows_path_is_rejected(self):
        for value in ("C:rules.txt", "/rules.txt"):
            with self.subTest(value=value):
                self.profile.update(dchatroom_rules_file=value)
                with self.assertRaisesRegex(LayoutConfigError, "relative to the profile"):
                    self.load()

    def test_removing_field_keeps_source_file(self):
        rules_file = self.layout.parent / "rules.txt"
        original = b"Use isolated test fixtures.\n"
        rules_file.write_bytes(original)
        self.profile.update(dchatroom_rules_file=rules_file.name)
        self.assertEqual(rules_file, self.load().dchatroom_rules_file)

        del self.profile["dchatroom_rules_file"]

        self.assertIsNone(self.load().dchatroom_rules_file)
        self.assertEqual(original, rules_file.read_bytes())


    def test_target_paths_are_required_and_resolved_from_the_profile(self):
        self.profile.update(dchatroom_rules_file="rules.txt")

        config = self.load()

        self.assertEqual(self.layout.parent / "dChatroom", config.dchatroom_install_dir)
        self.assertEqual(self.layout.parent / "room data", config.dchatroom_data_dir)
        for key in ("dchatroom_install_dir", "dchatroom_data_dir"):
            with self.subTest(key=key):
                with patch.dict(self.profile):
                    del self.profile[key]
                    with self.assertRaisesRegex(LayoutConfigError, "requires dchatroom_install_dir and"):
                        self.load()

    def test_startup_deadline_includes_both_pre_start_operations(self):
        self.profile.update(dchatroom_rules_file="rules.txt", startup_cmd=["./hook.exe"])
        layout = self.load()

        profile = Profile.for_launch(self.root, layout)

        self.assertEqual(START_TIMEOUT + startup_hook.HOOK_TIMEOUT + startup_hook.RULES_IMPORT_TIMEOUT,
                         profile.startup_timeout)


class StartupRulesImportTests(unittest.TestCase):
    RULES = b"#all Report blockers.\r\n#leader Review the release.\r\n#worker Run assigned checks.\r\n"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP))).resolve()
        self.source = self.root / "rules folder" / "rules.txt"
        self.install = self.root / "dChatroom install"
        self.room = self.root / "room data"
        self.program = self.install / "run.py"
        self.python = self.install / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.program.touch()
        self.room.mkdir()
        self.source.parent.mkdir()
        self.source.write_bytes(self.RULES)
        self.profile = self.root / "room.jsonc"
        (self.root / "templates.jsonc").write_text('{"pane_templates": {}}', encoding="utf-8")
        config = self.root / "config"
        config.mkdir()
        (config / "default.template.jsonc").write_text(
            '{"min_port": 8792, "max_port": 8792, "settings": {}}', encoding="utf-8",
        )
        self.write_profile()
        self.layout = load_layout(self.profile, root=self.root)
        self.layout.data_dir.mkdir(parents=True)
        web = self.root / "static"
        web.mkdir()
        (web / "index.html").touch()
        self.enterContext(patch.dict(os.environ, {"TERMGRID_INSTANCE_CONFIG": str(self.profile)}))
        self.enterContext(patch.multiple(service, ROOT=self.root, WEB=web, DATA=service.DATA, PORT=None,
                                         CONTROL_TOKEN=None, SHUTDOWN=None))
        self.enterContext(patch.object(service, "claim_port"))
        service.claim_port.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 8792)
        self.server = self.enterContext(patch("uvicorn.Server"))

    def write_profile(self, *, include_rules=True):
        profile = {
            "template_file": "templates.jsonc",
            "dchatroom_install_dir": self.install.name,
            "dchatroom_data_dir": self.room.name,
            "workspaces": [{"workspace": "Room", "panes": []}],
        }
        if include_rules:
            profile["dchatroom_rules_file"] = str(self.source.relative_to(self.root))
        self.profile.write_text(json.dumps(profile), encoding="utf-8")

    def test_hidden_runner_forwards_binary_stdin(self):
        with tempfile.TemporaryFile(dir=self.root) as stdin, tempfile.TemporaryFile(dir=self.root) as output:
            stdin.write(self.RULES)
            stdin.seek(0)
            code = startup_hook.run_command(
                [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
                service.app_root(), os.environ.copy(), output, timeout=10, stdin=stdin, cwd=self.install,
            )
            output.seek(0)
            self.assertEqual(self.RULES, output.read())
        self.assertEqual(0, code)

    def test_import_acknowledgment_precedes_server_and_omitting_field_skips_next_import(self):
        steps = []

        def import_command(argv, root, env, output, *, timeout, stdin, cwd):
            self.assertEqual([str(self.python), str(self.program), "--data-dir", str(self.room),
                              "--import-rules-stdin"], argv)
            self.assertEqual(self.install, cwd)
            self.assertEqual(self.RULES, stdin.read())
            self.assertEqual(startup_hook.RULES_IMPORT_TIMEOUT, timeout)
            self.assertFalse(list(self.layout.data_dir.glob(".termgrid-control-*")))
            steps.append("imported")
            return 0

        self.server.return_value.run.side_effect = lambda **kwargs: steps.append("serve")
        with patch.object(startup_hook, "run_command", side_effect=import_command) as importer:
            service.main()
            service.main()
            self.write_profile(include_rules=False)
            service.main()

        self.assertEqual(["imported", "serve", "imported", "serve", "serve"], steps)
        self.assertEqual(2, importer.call_count)
        self.assertEqual(self.RULES, self.source.read_bytes())

    def test_reusing_running_profile_skips_import(self):
        from backend.instance_lock import InstanceBusy

        with (patch.object(service, "InstanceLock", side_effect=InstanceBusy),
              patch.object(Profile, "find") as find,
              patch.object(startup_hook, "run_command") as importer):
            find.return_value.port = 8792
            service.main()

        importer.assert_not_called()
        self.server.assert_not_called()

    def test_missing_input_stops_before_server(self):
        self.source.unlink()
        with patch.object(startup_hook, "run_command") as importer:
            with self.assertRaisesRegex(RuntimeError, "rules file does not exist"):
                service.main()

        importer.assert_not_called()
        self.server.assert_not_called()

    def test_oversized_input_stops_before_server(self):
        self.source.write_bytes(b"x" * (startup_hook.RULES_IMPORT_MAX_BYTES + 1))
        with patch.object(startup_hook, "run_command") as importer:
            with self.assertRaisesRegex(RuntimeError, "rules file exceeds"):
                service.main()

        importer.assert_not_called()
        self.server.assert_not_called()

    def test_invalid_rules_or_post_commit_audit_failure_stops_before_server(self):
        for error in (b"Invalid rules text on line 2.", b"Rules committed. Import audit failed."):
            with self.subTest(error=error):
                def rejected(argv, root, env, output, **kwargs):
                    output.write(error)
                    return 1

                with patch.object(startup_hook, "run_command", side_effect=rejected):
                    with self.assertRaisesRegex(RuntimeError, error.decode("ascii")):
                        service.main()

        self.server.assert_not_called()

    def test_timeout_reports_outcome_unknown_and_stops_before_server(self):
        with patch.object(startup_hook, "run_command", side_effect=subprocess.TimeoutExpired("importer", 30)):
            with self.assertRaisesRegex(RuntimeError, "import outcome is unknown"):
                service.main()

        self.server.assert_not_called()
