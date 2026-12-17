import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.layout_config import Catalog, LayoutConfigError


class BadgeIconFileTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[2]
        scratch = parent if parent.name.casefold() == "temp" else parent / "Temp"
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="termgrid-badges-", dir=scratch)))
        self.catalog = self.root / "catalog.jsonc"
        self.badges = self.root / "static" / "assets" / "badges"
        self.badges.mkdir(parents=True)

    def load_badge(self, *, environ=None, **geometry):
        badge = {"colors": ["#334155", "#123ABC"], **geometry}
        source = {"pane_templates": {"fixture": {"executable": "unused.exe", "badge": badge}}}
        self.catalog.write_text(json.dumps(source, indent=2), encoding="utf-8")
        return Catalog.load(self.catalog, self.root, environ or {}).metadata[0]["badge"]

    def test_metadata_preserves_svg_reference_and_legacy_geometry(self):
        (self.badges / "test-icon_1.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
        for geometry in (
            {"iconFile": "assets/badges/test-icon_1.svg"},
            {"iconFile": "assets/badges/missing.svg"},
            {"fillPath": "M0 0L1 1", "strokePath": "M1 0L0 1"},
        ):
            with self.subTest(geometry=geometry):
                self.assertEqual({"colors": ["#334155", "#123ABC"], **geometry}, self.load_badge(**geometry))

    def test_rejects_unsafe_paths_at_the_icon_field(self):
        for path in (
            "/assets/badges/icon.svg",
            "C:/assets/badges/icon.svg",
            "C:assets/badges/icon.svg",
            "assets/badges/../icon.svg",
            r"assets\badges\icon.svg",
            "https://example.com/icon.svg",
            "//example.com/icon.svg",
            "assets/badges/%2e%2e/icon.svg",
            "assets/badges/icon.svg#fragment",
            "assets/badges/icon.svg?query",
            "assets/badges/icon.png",
            "assets/icon.svg",
        ):
            with self.subTest(path=path), self.assertRaisesRegex(LayoutConfigError, "badge iconFile") as raised:
                self.load_badge(iconFile=path)
            self.assertEqual(self.catalog, raised.exception.path)
            self.assertEqual(10, raised.exception.line)

    def test_rejects_mixed_or_missing_geometry(self):
        for inline in ({"fillPath": "M0 0"}, {"strokePath": "M0 0"}):
            with self.subTest(inline=inline), self.assertRaisesRegex(LayoutConfigError, "cannot be combined"):
                self.load_badge(iconFile="assets/badges/icon.svg", **inline)
        with self.assertRaisesRegex(LayoutConfigError, "badge requires"):
            self.load_badge()

    def test_rejects_links_outside_badges_in_the_served_static_directory(self):
        bundle = self.root / "_internal"
        static = bundle / "static"
        badges = static / "assets" / "badges"
        outside = static / "assets" / "other"
        outside.mkdir(parents=True)
        (outside / "alias.svg").touch()
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(badges))
        else:
            badges.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(LayoutConfigError, "resolves outside static/assets/badges"):
            self.load_badge(iconFile="assets/badges/alias.svg", environ={"TERMGRID_STATIC_DIR": str(static)})
        with (
            patch.object(sys, "_MEIPASS", str(bundle), create=True),
            self.assertRaisesRegex(LayoutConfigError, "resolves outside static/assets/badges"),
        ):
            self.load_badge(iconFile="assets/badges/alias.svg")
