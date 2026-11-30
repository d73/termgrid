import unittest
from pathlib import Path
from xml.etree import ElementTree

from backend.jsonc import Document
from scripts.portable.build_portable import SHIPPED_CONFIGS

ROOT = Path(__file__).resolve().parents[1]
SVG_NAMESPACE = "{http://www.w3.org/2000/svg}"
PATH_ATTRIBUTES = {"d", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"}


class BadgeAssetsTest(unittest.TestCase):
    def test_shipped_badges_reference_self_contained_svg_paths(self):
        references = set()
        for filename in SHIPPED_CONFIGS:
            catalog = Document(ROOT / filename).root.value
            for recipe in catalog.get("pane_templates", {}).values():
                badge = recipe.get("badge", {})
                if "iconFile" in badge:
                    self.assertRegex(badge["iconFile"], r"\Aassets/badges/[a-zA-Z0-9_-]+\.svg\Z")
                    references.add(ROOT / "static" / badge["iconFile"])

        self.assertTrue(references)
        for asset in sorted(references):
            with self.subTest(asset=asset.name):
                source = asset.read_text(encoding="utf-8")
                self.assertNotRegex(source, r"(?i)<!(?:DOCTYPE|ENTITY)|<\?xml-stylesheet")
                svg = ElementTree.fromstring(source)
                self.assertEqual(svg.tag, SVG_NAMESPACE + "svg")
                self.assertEqual(svg.attrib, {"viewBox": "0 0 24 24"})
                self.assertGreater(len(svg), 0)
                for path in svg:
                    self.assertEqual(path.tag, SVG_NAMESPACE + "path")
                    self.assertEqual(len(path), 0)
                    self.assertTrue(path.get("d"))
                    self.assertLessEqual(set(path.attrib), PATH_ATTRIBUTES)
                    for value in path.attrib.values():
                        self.assertNotRegex(value, r"(?i)url\s*\(|://")
