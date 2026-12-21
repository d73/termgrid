"""Exercise real filesystem commits across abrupt interpreter exits."""
import errno
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.state_io import write_bytes
from backend.team_store import TeamStore
from tests._test_paths import ROOT, TEMP


class RecoveryTests(unittest.TestCase):
    def store(self):
        root = Path(self.enterContext(TemporaryDirectory(dir=TEMP))) / "TermGrid"
        config = root / "config"
        config.mkdir(parents=True)
        shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
        return TeamStore(root)

    def test_failed_atomic_writes_preserve_existing_bytes_and_remove_staging_file(self):
        path = self.store().path
        path.write_bytes(b"original")
        for method, error in (("fsync", OSError(errno.ENOSPC, "full")), ("replace", PermissionError())):
            with patch("backend.state_io.os." + method, side_effect=error), self.assertRaises(OSError):
                write_bytes(path, b"new")
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(set(path.parent.iterdir()), {path, path.parent / "default.template.jsonc"})
