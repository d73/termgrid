"""Exercise the batch entry point without starting a real server or browser."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._test_paths import TEMP
else:
    from _test_paths import TEMP



class RetryTemporaryDirectory(tempfile.TemporaryDirectory):
    def cleanup(self):
        # The hidden helper can briefly retain a Windows directory handle after writing its marker.
        for attempt in range(20):
            try:
                return super().cleanup()
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)


@unittest.skipUnless(os.name == "nt", "Windows launch scripts")
class StartEntryTests(unittest.TestCase):
    def test_missing_config_reports_resolved_path_without_waiting_when_hidden(self):
        with RetryTemporaryDirectory(dir=TEMP) as directory:
            missing = Path(directory) / "missing config.json"
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(ROOT / "start.bat"), "--config", missing.name],
                cwd=directory, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(str(missing), result.stderr.decode(errors="replace"))
            self.assertNotIn("Press Enter", result.stderr.decode(errors="replace"))

    def run_entry(self, mode, config_name=None, inherited_generic=False, invalid=None):
        ai = config_name in {"ai.json", "ai.jsonc"}
        with RetryTemporaryDirectory(dir=TEMP) as directory:
            app = Path(directory) / "termgrid"
            app.mkdir()
            for name in ("start.bat", "generic.jsonc", "default-configs.jsonc", "templates.jsonc"):
                shutil.copy2(ROOT / name, app / name)
            shutil.copytree(ROOT / "scripts", app / "scripts")
            package = app / "backend"
            shutil.copytree(ROOT / "backend", package, ignore=shutil.ignore_patterns("__pycache__"))
            if ai:
                (app / config_name).write_text(
                    '{"profile":"ai","workspaces":[{"workspace":"Fixture","panes":[]}]}',
                    encoding="utf-8",
                )
            if invalid:
                (app / invalid).write_text("{\n \"damaged\": ,\n}", encoding="utf-8")
            (package / "launcher.py").write_text(
                "from pathlib import Path\nimport os, json\ndef main():\n"
                " root=Path.cwd()\n os.chdir(root.parent)\n tmp=root/'normal.tmp'\n"
                " keys=('TERMGRID_PROFILE', 'TERMGRID_PORT', 'TERMGRID_DATA_DIR', 'TERMGRID_INSTANCE_CONFIG')\n"
                " tmp.write_text(json.dumps({key: os.environ.get(key) for key in keys}))\n"
                " tmp.replace(root/'normal')\n return 0\n", encoding="utf-8",
            )
            (app / "scripts" / "setup" / "setup-termgrid.pyw").write_text("from pathlib import Path\nimport os\nroot=Path.cwd()\nos.chdir(root.parent)\n(root/'setup').touch()\n", encoding="utf-8")
            pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env.pop("PYTHONHOME", None)
            for key in ("TERMGRID_PORT", "TERMGRID_GENERIC_PORT", "TERMGRID_DATA_DIR", "TERMGRID_PROFILE"):
                env.pop(key, None)
            if inherited_generic:
                env.update(TERMGRID_PROFILE="generic", TERMGRID_PORT="1234", TERMGRID_DATA_DIR=str(app / "wrong-data"))
            env["TERMGRID_PYTHONW"] = pythonw if mode != "fresh" else str(app / "missing-pythonw.exe")
            env["TERMGRID_SETUP_PYTHONW"] = pythonw
            if mode == "pending":
                (app / ".termgrid-setup-pending").touch()
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(app / "start.bat"),
                 *(["--config", str(app / config_name)] if config_name else [])],
                cwd=app, env=env, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if invalid:
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{app / invalid}:2:".encode(), result.stderr)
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
                profile = "ai" if ai else "generic"
                self.assertEqual(actual["TERMGRID_PROFILE"], profile)
                self.assertEqual(Path(actual["TERMGRID_INSTANCE_CONFIG"]),
                                 app / (config_name if ai else "generic.jsonc"))
                if ai:
                    self.assertEqual(actual["TERMGRID_PORT"], "8791")
                    self.assertEqual(Path(actual["TERMGRID_DATA_DIR"]), app / "data")
                if not ai:
                    self.assertEqual(actual["TERMGRID_PORT"], "8792")
                    self.assertEqual(Path(actual["TERMGRID_DATA_DIR"]), app / "data" / "generic")

    def test_existing_environment_launches(self):
        self.run_entry("normal")

    def test_ai_launcher_preserves_default_environment(self):
        self.run_entry("normal", config_name="ai.jsonc")

    def test_ai_launcher_does_not_inherit_generic_instance(self):
        self.run_entry("normal", config_name="ai.jsonc", inherited_generic=True)

    def test_old_generic_name_still_launches(self):
        self.run_entry("normal", config_name="generic.json")

    def test_existing_legacy_user_layout_still_launches(self):
        self.run_entry("normal", config_name="ai.json")

    def test_missing_environment_starts_setup(self):
        self.run_entry("fresh")

    def test_pending_setup_resumes_setup(self):
        self.run_entry("pending")

    def test_invalid_layout_stops_before_launch(self):
        self.run_entry("normal", invalid="generic.jsonc")

    def test_invalid_catalog_stops_before_first_run_setup(self):
        self.run_entry("fresh", invalid="templates.jsonc")
