import tempfile
import unittest
from pathlib import Path

from scripts.portable.build_portable import write_portable_helpers


class PortableHelpersTest(unittest.TestCase):
    def test_shared_scripts_use_config_and_restart_stops_first(self):
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            write_portable_helpers(bundle)
            self.assertFalse((bundle / "stop-ai.bat").exists())
            self.assertFalse((bundle / "restart-ai.bat").exists())
            for name in ('generic.json', 'ai.json', 'derek.jsonc', 'templates.jsonc', 'default-configs.json'):
                self.assertTrue((bundle / name).exists())
            for name in ("start.bat", "stop.bat"):
                script = (bundle / name).read_text()
                self.assertIn("--config", script)
                self.assertIn("TERMGRID_LAUNCH_CONFIG", script)
            self.assertIn("%~dp0generic.json", script)
            start = (bundle / "start.bat").read_text()
            self.assertLess(start.index("--validate"), start.index('start ""'))
            self.assertIn("if errorlevel 1 exit /b 1", start)
            restart = (bundle / "restart.bat").read_text()
            self.assertIn('call "%~dp0stop.bat" --config "%config%" %force%', restart)
            self.assertIn('call "%~dp0start.bat" --config "%config%"', restart)
            self.assertIn("if errorlevel 1 exit /b 1", restart)


if __name__ == "__main__":
    unittest.main()
