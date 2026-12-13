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
        self.catalog = self.layout.parent / "templates.jsonc"
        self.catalog.write_text('{"pane_templates": {}}', encoding="utf-8")
        self.profile = {
            "template_file": "templates.jsonc",
            "dchatroom_install_dir": "dChatroom",
            "dchatroom_data_dir": "room data",
            "workspaces": [{"workspace": "Room", "panes": []}],
        }

    def load(self, *, environ=None):
        self.layout.write_text(json.dumps(self.profile), encoding="utf-8")
        return load_layout(self.layout, root=self.root, defaults={}, environ=environ)

    def set_catalog_install(self, install="${APP}/../dChatroom"):
        self.catalog.write_text(json.dumps({
            "variables": {"CHATROOM_DIR": install},
            "pane_templates": {},
        }), encoding="utf-8")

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
                with self.assertRaisesRegex(LayoutConfigError, "relative path without a drive or root"):
                    self.load()

    def test_removing_field_keeps_source_file(self):
        rules_file = self.layout.parent / "rules.txt"
        original = b"Use isolated test fixtures.\n"
        rules_file.write_bytes(original)
        self.profile.update(dchatroom_rules_file=rules_file.name)
        self.assertEqual(rules_file, self.load().dchatroom_rules_file)

        del self.profile["dchatroom_rules_file"]
        del self.profile["dchatroom_install_dir"], self.profile["dchatroom_data_dir"]

        self.assertIsNone(self.load().dchatroom_rules_file)
        self.assertEqual(original, rules_file.read_bytes())

    def test_existing_explicit_install_and_data_paths_are_profile_relative(self):
        self.profile.update(dchatroom_rules_file="rules.txt")

        config = self.load()

        self.assertEqual(self.layout.parent / "dChatroom", config.dchatroom_install_dir)
        self.assertEqual(self.layout.parent / "room data", config.dchatroom_data_dir)

    def test_one_line_3_ai_profile_uses_selected_catalog_install_and_its_data_subdirectory(self):
        self.set_catalog_install()
        del self.profile["dchatroom_install_dir"], self.profile["dchatroom_data_dir"]
        self.profile.update(dchatroom_rules_file="rules.txt")

        config = self.load(environ={"CHATROOM_DIR": str(self.root / "unused")})

        expected_install = self.root.parent / "dChatroom"
        self.assertEqual(self.layout.parent / "rules.txt", config.dchatroom_rules_file)
        self.assertEqual(expected_install, config.dchatroom_install_dir.resolve())
        self.assertEqual(expected_install / "data", config.dchatroom_data_dir.resolve())

    def test_explicit_install_overrides_catalog_and_supplies_default_data(self):
        self.set_catalog_install()
        del self.profile["dchatroom_data_dir"]
        self.profile.update(dchatroom_rules_file="rules.txt", dchatroom_install_dir="alternate")

        config = self.load()

        self.assertEqual(self.layout.parent / "alternate", config.dchatroom_install_dir)
        self.assertEqual(self.layout.parent / "alternate" / "data", config.dchatroom_data_dir)

    def test_explicit_data_path_overrides_default_data(self):
        self.set_catalog_install("catalog install")
        del self.profile["dchatroom_install_dir"]
        self.profile.update(dchatroom_rules_file="rules.txt")

        config = self.load()

        self.assertEqual(self.catalog.parent / "catalog install", config.dchatroom_install_dir)
        self.assertEqual(self.layout.parent / "room data", config.dchatroom_data_dir)

    def test_missing_catalog_declaration_does_not_fall_back_to_environment(self):
        del self.profile["dchatroom_install_dir"]
        self.profile.update(dchatroom_rules_file="rules.txt")

        with self.assertRaisesRegex(LayoutConfigError, "CHATROOM_DIR in the selected catalog"):
            self.load(environ={"CHATROOM_DIR": str(self.root / "unused")})

    def test_invalid_catalog_expansion_fails_before_startup(self):
        self.set_catalog_install('${MISSING_CHATROOM_LOCATION}')
        del self.profile["dchatroom_install_dir"]
        self.profile.update(dchatroom_rules_file="rules.txt")

        with self.assertRaisesRegex(LayoutConfigError, "MISSING_CHATROOM_LOCATION"):
            self.load(environ={})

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

    def use_catalog_target(self, install):
        (self.root / "templates.jsonc").write_text(json.dumps({
            "variables": {"CHATROOM_DIR": str(install)},
            "pane_templates": {},
        }), encoding="utf-8")
        profile = json.loads(self.profile.read_text(encoding="utf-8"))
        profile.pop("dchatroom_install_dir", None)
        profile.pop("dchatroom_data_dir", None)
        self.profile.write_text(json.dumps(profile), encoding="utf-8")

    def test_catalog_install_and_default_room_are_passed_before_starting_server(self):
        self.use_catalog_target(self.install)
        room = self.install / "data"
        room.mkdir()

        def import_command(argv, root, env, output, *, timeout, stdin, cwd):
            self.assertEqual([str(self.python), str(self.program), "--data-dir", str(room),
                              "--import-rules-stdin"], argv)
            self.assertEqual(self.RULES, stdin.read())
            self.server.assert_not_called()
            return 0

        with patch.object(startup_hook, "run_command", side_effect=import_command) as importer:
            service.main()

        importer.assert_called_once()
        self.server.return_value.run.assert_called_once()

    def test_missing_default_folders_stop_before_importer_or_server(self):
        for install, error in ((self.root / "absent", "installation is incomplete"),
                               (self.install, "room data directory does not exist")):
            with self.subTest(error=error):
                self.use_catalog_target(install)
                with patch.object(startup_hook, "run_command") as importer:
                    with self.assertRaisesRegex(RuntimeError, error):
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
