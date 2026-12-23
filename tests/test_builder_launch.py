"""Exercise the actual Windows batch and VBS handoff without opening a window."""

import os
import shutil
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend import launch_entry
from tests._test_paths import ROOT, TEMP


class BuilderLaunchTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows exclusive sockets")
    def test_concurrent_builders_use_separate_origins(self):
        from backend.team_builder import bind_builder

        with socket.socket() as first, socket.socket() as second:
            for sock in (first, second):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                bind_builder(sock)
                sock.listen()
            self.assertGreater(second.getsockname()[1], first.getsockname()[1])

    def test_builder_skips_layout(self):
        with (
            patch.object(launch_entry, "select_layout", side_effect=AssertionError),
            patch("backend.team_builder.launch_builder", return_value=0) as launch,
        ):
            self.assertEqual(launch_entry.main(["--team-builder", "--validate"]), 0)
            launch.assert_not_called()
            self.assertEqual(launch_entry.main(["--team-builder"]), 0)
            launch.assert_called_once_with(ROOT)

    def test_batch_entry_points(self):
        with TemporaryDirectory(dir=TEMP) as tmp:
            root = Path(tmp) / "test builder"
            shutil.copytree(ROOT / "backend", root / "backend", ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(ROOT / "scripts/setup", root / "scripts/setup")
            for name in ("start.bat", "team-builder.bat"):
                shutil.copyfile(ROOT / name, root / name)
            (root / "backend/team_builder.py").write_text(
                "def launch_builder(root):\n    (root / 'opened').touch()\n    return 0\n"
            )
            env = {**os.environ, "TERMGRID_PYTHONW": str(Path(sys.executable).with_name("pythonw.exe"))}
            env.pop("PYTHONPATH", None)
            marker = root / "opened"
            for command in (["team-builder.bat"], ["start.bat", "--team-builder"]):
                result = subprocess.run(
                    [os.environ["COMSPEC"], "/d", "/c", *command], cwd=root, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=20,
                )
                self.assertEqual(result.returncode, 0, result)
                deadline = time.monotonic() + 8
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(marker.exists(), command)
                marker.unlink()
