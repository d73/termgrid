import tempfile
import unittest
from pathlib import Path

from scripts.portable.build_portable import write_portable_helpers
from tests._test_paths import ROOT, TEMP


class PortableHelpersTest(unittest.TestCase):
    def test_shared_scripts_use_the_selected_config_and_delegate_restart(self):
        with tempfile.TemporaryDirectory(dir=TEMP) as directory:
            bundle = Path(directory)
            write_portable_helpers(bundle)
            self.assertFalse((bundle / "stop-ai.bat").exists())
            self.assertFalse((bundle / "restart-ai.bat").exists())
            self.assertFalse((bundle / 'ai.jsonc').exists())
            self.assertFalse((bundle / 'ai.json').exists())
            for name in ('default.jsonc', 'derek.jsonc', 'generic.jsonc', 'generic.json', 'templates.jsonc',
                         'default-configs.jsonc'):
                self.assertFalse((bundle / name).exists())
            for name in ('config/layouts/default.jsonc', 'config/layouts/derek.jsonc', 'config/agentchattr.jsonc',
                         'config/default.jsonc'):
                self.assertEqual((ROOT / name).read_bytes(), (bundle / name).read_bytes())
                self.assertFalse((bundle / Path(name).with_suffix('.json')).exists())
            start = (bundle / "start.bat").read_text()
            self.assertIn("--config", start)
            self.assertIn('"TERMGRID_LAUNCH_CONFIG=default.jsonc"', start)
            self.assertLess(start.index("--validate"), start.index('start ""'))
            self.assertIn("if errorlevel 1 exit /b 1", start)
            self.assertIn('control.bat" portable-stop %*', (bundle / "stop.bat").read_text())
            self.assertIn('control.bat" restart %*', (bundle / "restart.bat").read_text())
            for name in ("control.bat", "interactive-console.ps1"):
                path = Path("scripts/setup") / name
                self.assertEqual((ROOT / path).read_bytes(), (bundle / path).read_bytes())


if __name__ == "__main__":
    unittest.main()
