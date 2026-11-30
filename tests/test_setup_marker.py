"""Exercise Windows setup state with the real lock and isolated installs."""

import os
import subprocess
import sys
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest.mock import patch

if __package__:
    from ._test_paths import ROOT, TEMP
    from .layout_fixture import RetryTemporaryDirectory
else:
    from _test_paths import ROOT, TEMP
    from layout_fixture import RetryTemporaryDirectory


@unittest.skipUnless(os.name == "nt", "Windows setup")
class SetupMarkerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(RetryTemporaryDirectory(dir=TEMP))
        self.root = Path(directory)
        self.data = self.root / "data"
        self.venv = self.data / ".venv"
        self.marker = self.data / ".termgrid-setup-pending"
        self.legacy_marker = self.root / self.marker.name
        script = ROOT / "scripts" / "setup" / "setup-termgrid.pyw"
        loader = SourceFileLoader("setup_termgrid", str(script))
        spec = spec_from_loader(loader.name, loader)
        self.setup = module_from_spec(spec)
        with patch.object(sys, "path", sys.path.copy()):
            loader.exec_module(self.setup)
        self.enterContext(patch.multiple(
            self.setup, ROOT=self.root, DATA=self.data, VENV=self.venv,
            MARKER=self.marker, LEGACY_MARKER=self.legacy_marker,
        ))
        self.enterContext(patch.object(self.setup, "notice"))
        self.report = self.enterContext(patch.object(self.setup, "report"))
        self.install = self.enterContext(patch.object(self.setup.subprocess, "run", side_effect=self.install_step))
        self.launch = self.enterContext(patch.object(self.setup.subprocess, "Popen"))

    def install_step(self, command, **kwargs):
        self.assertTrue(self.marker.is_file())
        self.assertTrue(kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
        self.assertEqual(kwargs["env"]["PYTHONDONTWRITEBYTECODE"], "1")
        if command[2] == "venv":
            scripts = self.venv / "Scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (scripts / "pythonw.exe").touch()

    def test_fresh_install_clears_marker_and_late_helper_does_not_reinstall(self):
        self.assertEqual(self.setup.main(), 0)
        self.assertEqual(self.setup.main(), 0)
        self.assertEqual(self.install.call_count, 2)
        self.launch.assert_called_once()
        self.report.assert_not_called()
        self.assertTrue((self.data / "setup.log").is_file())
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.legacy_marker.exists())

    def test_legacy_install_failure_keeps_recovery_markers_until_success(self):
        self.venv.mkdir(parents=True)
        self.legacy_marker.touch()
        self.install.side_effect = subprocess.CalledProcessError(1, "venv")
        self.assertEqual(self.setup.main(), 1)
        self.assertTrue(self.marker.is_file())
        self.assertTrue(self.legacy_marker.is_file())
        self.launch.assert_not_called()
        self.install.side_effect = self.install_step
        self.assertEqual(self.setup.main(), 0)
        self.launch.assert_called_once()
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.legacy_marker.exists())

    def test_second_install_attempt_leaves_pending_setup_alone(self):
        self.data.mkdir()
        self.marker.touch()
        lock = self.setup.InstanceLock(self.data / ".termgrid-setup.lock")
        try:
            self.assertEqual(self.setup.main(), 0)
            self.assertTrue(self.marker.is_file())
            self.install.assert_not_called()
            self.launch.assert_not_called()
        finally:
            lock.close()
