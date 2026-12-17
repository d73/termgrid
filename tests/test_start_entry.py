"""Exercise the batch entry point without starting a real server or browser."""

import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
    from .layout_fixture import RetryTemporaryDirectory
else:
    from _test_paths import TEMP
    from layout_fixture import RetryTemporaryDirectory


@unittest.skipUnless(os.name == "nt", "Windows launch scripts")
class StartEntryTests(unittest.TestCase):
    def test_missing_config_reports_resolved_path_without_waiting_when_hidden(self):
        with RetryTemporaryDirectory(dir=TEMP) as directory:
            missing = Path(directory) / "missing config.json"
            env = os.environ | {"TERMGRID_SETUP_PYTHONW": str(Path(sys.executable).with_name("pythonw.exe"))}
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(ROOT / "start.bat"), "--config", missing.name],
                cwd=directory, env=env, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(str(missing), result.stderr.decode(errors="replace"))
            self.assertNotIn("Press Enter", result.stderr.decode(errors="replace"))

    def run_entry(self, mode, config_name=None, inherited_generic=False, invalid=None, *, relative=False):
        ai = config_name == "ai.jsonc"
        with RetryTemporaryDirectory(dir=TEMP) as directory:
            app = Path(directory) / "termgrid"
            app.mkdir()
            shutil.copy2(ROOT / "start.bat", app / "start.bat")
            shutil.copytree(ROOT / 'config', app / 'config')
            shutil.copytree(ROOT / "scripts", app / "scripts")
            package = app / "backend"
            shutil.copytree(ROOT / "backend", package, ignore=shutil.ignore_patterns("__pycache__"))
            if config_name == "derek.jsonc":
                layouts = app / "config" / "layouts"
                layouts.mkdir()
                (layouts / config_name).write_text(
                    '{"profile":"derek-agentchattr","template_file":"../agentchattr.jsonc",'
                    '"workspaces":[{"workspace":"Fixture","panes":[]}]}',
                    encoding="utf-8",
                )
                (app / "config" / "agentchattr.jsonc").write_text('{"pane_templates":{}}', encoding="utf-8")
            if ai:
                (app / config_name).write_text(
                    '{"profile":"ai","port":8791,"workspaces":[{"workspace":"Fixture","panes":[]}]}',
                    encoding="utf-8",
                )
            if invalid:
                (app / invalid).write_text("{\n \"damaged\": ,\n}", encoding="utf-8")
            (package / "launcher.py").write_text(
                "from pathlib import Path\nimport os, json\ndef main(layout):\n"
                " root=Path.cwd()\n os.chdir(root.parent)\n tmp=root/'normal.tmp'\n"
                " keys=('TERMGRID_PROFILE', 'TERMGRID_PORT', 'TERMGRID_DATA_DIR', 'TERMGRID_INSTANCE_CONFIG')\n"
                " tmp.write_text(json.dumps({key: os.environ.get(key) for key in keys}"
                " | {'catalog': str(layout.catalog.path)}))\n"
                " tmp.replace(root/'normal')\n return 0\n", encoding="utf-8",
            )
            (app / "scripts" / "setup" / "setup-termgrid.pyw").write_text("from pathlib import Path\nimport os\nroot=Path.cwd()\nos.chdir(root.parent)\n(root/'setup').touch()\n", encoding="utf-8")
            pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env.pop("PYTHONHOME", None)
            for key in (
                "TERMGRID_PORT", "TERMGRID_GENERIC_PORT", "TERMGRID_DATA_DIR",
                "TERMGRID_PROFILE", "TERMGRID_INSTANCE_CONFIG",
            ):
                env.pop(key, None)
            if inherited_generic:
                env.update(TERMGRID_PROFILE="generic", TERMGRID_PORT="1234", TERMGRID_DATA_DIR=str(app / "wrong-data"))
            env["TERMGRID_PYTHONW"] = pythonw if mode != "fresh" else str(app / "missing-pythonw.exe")
            env["TERMGRID_SETUP_PYTHONW"] = pythonw
            if mode == "pending":
                marker_dir = app / "data"
                marker_dir.mkdir(exist_ok=True)
                (marker_dir / ".termgrid-setup-pending").touch()
            config_arg = str(app / config_name) if config_name else None
            if relative:
                config_arg = str(Path(app.name) / "config/layouts" / config_name)
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(app / "start.bat"),
                 *(["--config", config_arg] if config_arg else [])],
                cwd=app.parent if relative else app, env=env, capture_output=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if invalid:
                self.assertEqual(result.returncode, 1)
                diagnostics = "".join(line.lstrip() for line in result.stderr.decode(errors="replace").splitlines())
                self.assertIn(f"{app / invalid}:2:", diagnostics)
                self.assertFalse((app / "normal").exists())
                self.assertFalse((app / "setup").exists())
                return
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            expected = app / ("normal" if mode == "normal" else "setup")
            deadline = time.monotonic() + 10
            while not expected.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(expected.exists(), f"{mode}: expected helper was not invoked")
            self.assertFalse((app / ("setup" if mode == "normal" else "normal")).exists())
            if mode == "normal":
                import json
                actual = json.loads(expected.read_text())
                shipped = app / "config" / "layouts"
                if config_name == "derek.jsonc":
                    self.assertEqual("derek-agentchattr", actual["TERMGRID_PROFILE"])
                    self.assertEqual(shipped / config_name, Path(actual["TERMGRID_INSTANCE_CONFIG"]))
                    self.assertEqual(app / "config" / "agentchattr.jsonc", Path(actual["catalog"]))
                    return
                profile = "ai" if ai else "default"
                self.assertEqual(actual["TERMGRID_PROFILE"], profile)
                self.assertEqual(Path(actual["TERMGRID_INSTANCE_CONFIG"]),
                                 app / config_name if ai else app / "config" / "default.jsonc")
                self.assertEqual(actual['TERMGRID_PORT'], '8791' if ai else None)
                self.assertEqual(Path(actual['TERMGRID_DATA_DIR']), app / 'logs' / 'runtime' / profile)

    def test_existing_environment_launches(self):
        self.run_entry("normal")

    def test_desktop_shortcut_resolves_relative_layout_and_catalog(self):
        self.run_entry("normal", config_name="derek.jsonc", relative=True)

    def test_ai_launcher_preserves_default_environment(self):
        self.run_entry("normal", config_name="ai.jsonc")

    def test_ai_launcher_does_not_inherit_generic_instance(self):
        self.run_entry("normal", config_name="ai.jsonc", inherited_generic=True)

    def test_missing_environment_starts_setup(self):
        self.run_entry("fresh")

    def test_pending_setup_resumes_setup(self):
        self.run_entry("pending")

    def test_invalid_layout_stops_before_launch(self):
        self.run_entry("normal", invalid="config/default.jsonc")

    def test_invalid_catalog_stops_before_first_run_setup(self):
        self.run_entry("fresh", invalid="config/default.template.jsonc")
