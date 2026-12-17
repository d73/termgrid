import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.layout_config import load_layout
from scripts.portable import build_portable
from tests._test_paths import ROOT, TEMP


class PortableHelpersTest(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(dir=TEMP)))
        self.source = directory / "source"
        self.bundle = directory / "bundle"
        self.public_configs = {
            "config/default.jsonc":
                b'{"profile":"default","workspaces":[{"workspace":"Workspace","panes":[]}]}\n',
            "config/default.template.jsonc":
                b'{"min_port":8791,"max_port":8800,"settings":{},'
                b'"pane_templates":{"cmd":{"executable":"cmd.exe"}}}\n',
            "config/example.config.jsonc":
                b'{"profile":"example","template_file":"./default.template.jsonc",'
                b'"workspaces":[{"workspace":"Example","panes":["cmd"]}]}\n',
        }
        self.control_files = ("restart.bat", "scripts/setup/control.bat", "scripts/setup/interactive-console.ps1")
        for name, content in self.public_configs.items():
            self.write_source_file(name, content)
        for name in self.control_files:
            self.write_source_file(name, (ROOT / name).read_bytes())
        self.enterContext(patch.object(build_portable, "ROOT", self.source))

    def write_source_file(self, name, content):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def test_copies_only_public_configs_with_or_without_personal_files(self):
        personal_files = (
            "config/dChatroom/Claude.md", "config/dChatroom/GEMINI.md", "config/dChatroom/Prime.md",
            "config/dChatroom/worker.md", "config/dChatroom/rules.md", "config/custom.template.jsonc",
            "config/layouts/default.jsonc", "derek.jsonc", "templates.jsonc", "ai.jsonc",
            "start-ai-dchatroom.bat", "stop-ai.bat", "restart-ai.bat", "data/settings.json",
        )
        expected_files = {*self.public_configs, *self.control_files, "start.bat", "stop.bat"}
        for personal_files_present in (False, True):
            with self.subTest(personal_files_present=personal_files_present):
                if personal_files_present:
                    for name in personal_files:
                        self.write_source_file(name, b"personal fixture\n")
                bundle = self.bundle / ("with-personal" if personal_files_present else "public-only")
                build_portable.write_portable_helpers(bundle)
                self.assertEqual(
                    {path.relative_to(bundle).as_posix() for path in bundle.rglob("*") if path.is_file()},
                    expected_files,
                )
                for name, content in self.public_configs.items():
                    self.assertEqual((bundle / name).read_bytes(), content)

                example = load_layout(bundle / "config/example.config.jsonc", root=bundle)
                self.assertEqual(example.profile, "example")

    def test_release_checks_reject_private_or_untracked_files(self):
        build_portable.write_portable_helpers(self.bundle)
        public = {"static/app.js"}
        script = self.bundle / "_internal/static/app.js"
        script.parent.mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "Missing frontend"):
            build_portable.check_contents(self.bundle, public)
        script.touch()
        build_portable.check_contents(self.bundle, public)
        for name in ("config/teams.jsonc", "data/settings.json", "_internal/server.log",
                     "_internal/static/local.js", "_internal/.env"):
            with self.subTest(name=name):
                path = self.bundle / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                with self.assertRaises(RuntimeError):
                    build_portable.check_contents(self.bundle, public)
                path.unlink()

    def test_both_programs_are_signed_and_verified_before_publication(self):
        with patch.object(build_portable.subprocess, "run") as run:
            build_portable.sign_programs(self.bundle, "fixture", "https://example.invalid")
        calls = run.call_args_list
        self.assertEqual([call.args[0][1] for call in calls], ["sign", "verify"] * 2)
        self.assertTrue(all(call.kwargs["check"] for call in calls))
        for index, name in enumerate(("termgrid.exe", "termgrid-service.exe")):
            for call in calls[2 * index:2 * index + 2]:
                self.assertEqual(call.args[0][-1], self.bundle / name)

    def test_shared_scripts_use_the_selected_config_and_delegate_restart(self):
        bundle = self.bundle
        build_portable.write_portable_helpers(bundle)
        start = (bundle / "start.bat").read_text()
        self.assertIn("--config", start)
        self.assertIn('"TERMGRID_LAUNCH_CONFIG="', start)
        self.assertIn('"TERMGRID_LAUNCH_CONFIG=%~2"', start)
        self.assertLess(start.index("--validate"), start.index('start ""'))
        self.assertIn("if errorlevel 1 exit /b 1", start)
        self.assertIn('control.bat" portable-stop %*', (bundle / "stop.bat").read_text())
        self.assertIn('control.bat" restart %*', (bundle / "restart.bat").read_text())
        for name in self.control_files:
            self.assertEqual((self.source / name).read_bytes(), (bundle / name).read_bytes())


class PortableExampleSmokeTest(unittest.TestCase):
    def test_shipped_example_loads_with_production_defaults(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            bundle = Path(directory)
            build_portable.write_portable_helpers(bundle)
            example = load_layout(bundle / "config/example.config.jsonc", root=bundle)
            self.assertEqual(example.profile, "example")
            self.assertEqual(example.catalog.path, bundle / "config/default.template.jsonc")
            self.assertEqual(example.panes[0]["title"], "Command Prompt")


if __name__ == "__main__":
    unittest.main()
