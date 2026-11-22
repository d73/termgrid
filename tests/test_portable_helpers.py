import tempfile
import unittest
from pathlib import Path

from scripts.portable.build_portable import write_portable_helpers


class PortableHelpersTest(unittest.TestCase):
    def test_ai_restart_targets_ai_stop_and_start(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            write_portable_helpers(bundle)
            restart = (bundle / "restart-ai.bat").read_text()
            self.assertIn('call "%~dp0stop-ai.bat" %*', restart)
            self.assertIn('if errorlevel 1 exit /b %errorlevel%', restart)
            self.assertIn('call "%~dp0start-ai.bat"', restart)
            self.assertIn('call "%~dp0ai-env.bat"', (bundle / "start-ai.bat").read_text())
            self.assertIn('call "%~dp0ai-env.bat"', (bundle / "stop-ai.bat").read_text())


if __name__ == "__main__":
    unittest.main()
