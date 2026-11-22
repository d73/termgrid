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
TEMP = ROOT.parent if ROOT.parent.name.lower() == "temp" else ROOT.parent / "Temp"


@unittest.skipUnless(os.name == "nt", "Windows launch scripts")
class StartEntryTests(unittest.TestCase):
    def run_entry(self, mode):
        TEMP.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            app = Path(directory)
            for name in ("start.bat", "start-termgrid.bat", "start-termgrid.vbs"):
                shutil.copy2(ROOT / name, app / name)
            package = app / "termgrid"
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "launcher.py").write_text("from pathlib import Path\nPath('normal').touch()\n", encoding="utf-8")
            (app / "setup-termgrid.pyw").write_text("from pathlib import Path\nPath('setup').touch()\n", encoding="utf-8")
            pythonw = str(Path(sys.executable).with_name("pythonw.exe"))
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            env.pop("PYTHONHOME", None)
            env["TERMGRID_PYTHONW"] = pythonw if mode != "fresh" else str(app / "missing-pythonw.exe")
            env["TERMGRID_SETUP_PYTHONW"] = pythonw
            if mode == "pending":
                (app / ".termgrid-setup-pending").touch()
            result = subprocess.run(
                [os.environ["ComSpec"], "/d", "/c", str(app / "start.bat")],
                cwd=app, env=env, capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            expected = app / ("normal" if mode == "normal" else "setup")
            deadline = time.monotonic() + 10
            while not expected.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(expected.exists(), f"{mode}: expected helper was not invoked")
            self.assertFalse((app / ("setup" if mode == "normal" else "normal")).exists())

    def test_existing_environment_launches(self):
        self.run_entry("normal")

    def test_missing_environment_starts_setup(self):
        self.run_entry("fresh")

    def test_pending_setup_resumes_setup(self):
        self.run_entry("pending")
