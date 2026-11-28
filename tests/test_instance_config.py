"""Parity between loader geometry and the browser workspace grid."""

import json
import subprocess
import unittest
from pathlib import Path

from backend.layout_config import auto_tile

ROOT = Path(__file__).resolve().parent.parent


class InstanceConfigTests(unittest.TestCase):
    def test_automatic_tiling_matches_browser(self):
        script = '''import { autoRetile } from './static/grid.js';
const result = [];
for (let n = 0; n <= 32; n++) {
  const layout = Object.fromEntries(Array.from({length:n}, (_, i) => [`p${i}`, {x:0, y:i, w:3, h:3}]));
  result.push(autoRetile(layout));
}
console.log(JSON.stringify(result));'''
        browser = json.loads(subprocess.check_output(['node', '--input-type=module', '-e', script], cwd=ROOT, text=True))
        self.assertEqual(browser, [auto_tile([f'p{i}' for i in range(n)]) for n in range(33)])
