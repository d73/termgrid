import tempfile
import unittest
from pathlib import Path

from scripts.portable.build_portable import write_portable_helpers
from tests._test_paths import ROOT, TEMP


class PortableHelpersTest(unittest.TestCase):
    def test_shared_scripts_use_config_and_restart_stops_first(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            bundle = Path(directory)
            write_portable_helpers(bundle)
            self.assertFalse((bundle / "stop-ai.bat").exists())
            self.assertFalse((bundle / "restart-ai.bat").exists())
            self.assertFalse((bundle / 'ai.jsonc').exists())
            self.assertFalse((bundle / 'ai.json').exists())
            for name in ('generic.jsonc', 'derek.jsonc', 'templates.jsonc', 'default-configs.jsonc'):
                self.assertEqual((ROOT / name).read_bytes(), (bundle / name).read_bytes())
                self.assertFalse((bundle / Path(name).with_suffix('.json')).exists())
            for name in ("start.bat", "stop.bat"):
                script = (bundle / name).read_text()
                self.assertIn("--config", script)
                self.assertIn("TERMGRID_LAUNCH_CONFIG", script)
                self.assertIn('"TERMGRID_LAUNCH_CONFIG=%~dp0generic.jsonc"', script)
            start = (bundle / "start.bat").read_text()
            self.assertLess(start.index("--validate"), start.index('start ""'))
            self.assertIn("if errorlevel 1 exit /b 1", start)
            restart = (bundle / "restart.bat").read_text()
            self.assertIn('call "%~dp0stop.bat" --config "%config%" %force%', restart)
            self.assertIn('call "%~dp0start.bat" --config "%config%"', restart)
            self.assertIn('call "%~dp0stop.bat" %force%', restart)
            self.assertIn('call "%~dp0start.bat"\n', restart)
            self.assertIn("if errorlevel 1 exit /b 1", restart)


if __name__ == "__main__":
    unittest.main()
