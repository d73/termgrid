import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from backend.layout_config import LayoutConfigError, auto_tile, load_layout, serialize_layout


class LayoutConfigTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[2]
        scratch = parent if parent.name.casefold() == "temp" else parent / "Temp"
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="termgrid-jsonc-", dir=scratch)))
        self.layout = self.root / "layout.jsonc"
        self.catalog = self.root / 'config' / 'default.jsonc'
        self.catalog.parent.mkdir()
        self.python = Path(sys.executable).resolve()
        self.environ = {"PATH": str(self.python.parent), "FIXTURE_PYTHON": str(self.python)}
        self.defaults = {"min_port": 8791, "max_port": 8800,
                         "settings": {"fontSize": 14, "theme": "system"}}
        self.catalog.write_text('''{
  "min_port": 8791, "max_port": 8800, "settings": {},
  // The spare recipe may refer to software absent from the machine.
  "variables": {"BASE": "${APP}", "EXE": "${FIXTURE_PYTHON}"},
  "template_types": {
    "base": {"executable": "${EXE}", "cwd": "${BASE}", "ptyBridge": true, "autoStart": true},
    "child": {"template_type": "base", "env": {"ONE": "child"}}
  },
  "pane_templates": {
    "fixture": {"template_type": "child", "configurable": true,
                "args": ["--name", "${name}", "literal // comment", ""]},
    "spare": {"executable": "${APP}/missing.exe", "requires": ["${APP}/missing.txt"],
              "icon": "example", "badge": {"colors": ["#334155"], "strokePath": "M0 0L1 1"}}
  },
}''', encoding="utf-8")

    def load(self, raw=None, *, source=None):
        if raw is not None:
            self.layout.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        return load_layout(self.layout, root=self.root, environ=self.environ, defaults=self.defaults, source=source)

    def test_inherited_recipe_groups_preserve_argv_and_defaults(self):
        cfg = self.load({"profile": "generic", "settings": {"fontSize": 18}, "keep_running_without_browser": True,
                         "workspaces": [{"workspace": "Tools", "panes": [
                             "fixture", {"template": "fixture", "names": ["Big Bird 1", "Unit 2"], "autoStart": False},
                         ]}, {"workspace": "Empty", "panes": []}]})
        self.assertIsNone(cfg.port)
        self.assertEqual(self.root / 'data' / 'generic', cfg.data_dir)
        self.assertTrue(cfg.keep_running_without_browser)
        self.assertTrue(cfg.settings["saveLayoutOnEdit"])
        self.assertEqual({"fontSize": 18, "theme": "system"},
                         {key: cfg.settings[key] for key in ("fontSize", "theme")})
        self.assertEqual(["fixture", "Big Bird 1", "Unit 2"], [pane["title"] for pane in cfg.panes])
        grouped = cfg.panes[1]
        self.assertEqual([str(self.python), "--name", "Big Bird 1", "literal // comment", ""], grouped["command"])
        self.assertEqual({"ONE": "child"}, grouped["env"])
        self.assertFalse(grouped["autoStart"])
        self.assertTrue(grouped["ptyBridge"])
        self.assertEqual(auto_tile([pane["id"] for pane in cfg.panes]), cfg.workspaces[0]["layout"])
        self.assertEqual({}, cfg.workspaces[1]["layout"])
        self.assertTrue(cfg.catalog.metadata[0]["usesPaneName"])
        self.assertTrue(cfg.catalog.metadata[0]["configurable"])
        self.assertFalse(cfg.catalog.metadata[0]["other"])
        self.assertEqual("example", cfg.catalog.metadata[1]["icon"])
        self.assertEqual({"colors": ["#334155"], "strokePath": "M0 0L1 1"}, cfg.catalog.metadata[1]["badge"])
        self.assertEqual("${name}", cfg.catalog.templates["fixture"]["args"][1])

    def test_source_errors_include_file_line_and_column(self):
        checks = (
            ('{\n  "workspaces": [{"workspace":"Tools","panes":["missing"]}]\n}', 2, "unknown pane template"),
            ('{\n  "workspaces": [{"workspace":"Tools","panes":["fixture","fixture"]}]\n}', 2, "duplicate pane"),
            ('{\n  "workspaces": [],\n  "workspaces": []\n}', 3, "duplicate property"),
            ('{\n  "workspaces" []\n}', 2, "expected ':'"),
            ('{\n  "workspaces": [{"workspace":"Empty","panes":[]}],\n'
             '  "settings": {"saveLayoutOnEdit": "no"}\n}', 3, "saveLayoutOnEdit must be a boolean"),
        )
        for source, line, problem in checks:
            with self.subTest(problem=problem), self.assertRaisesRegex(LayoutConfigError, problem) as raised:
                self.load(source=source)
            self.assertEqual(self.layout, raised.exception.path)
            self.assertEqual(line, raised.exception.line)
            self.assertGreater(raised.exception.column, 1)

        self.catalog.write_text('{\n  "pane_templates": {"fixture": {"template_type": "missing"}},\n'
                                '  "min_port": 8791, "max_port": 8800, "settings": {}\n}', encoding="utf-8")
        with self.assertRaisesRegex(LayoutConfigError, "unknown template type") as raised:
            self.load(source='{"workspaces":[{"workspace":"Empty","panes":[]}]}')
        self.assertEqual((self.catalog, 2), (raised.exception.path, raised.exception.line))

    def test_catalog_selection_lookup_and_instantiated_path_validation(self):
        other = self.root / "alternate.jsonc"
        other.write_text(json.dumps({"pane_templates": {
            "fixture": {"executable": {"findOnPath": ["not-present.exe", self.python.name]},
                        "requires": ["${APP}/also-missing.txt"]},
        }}), encoding="utf-8")
        raw = {"templates": other.name, "workspaces": [{"workspace": "Tools", "panes": []}]}
        cfg = self.load(raw)
        self.assertEqual(other, cfg.catalog.path)
        self.assertFalse(cfg.panes)
        raw["workspaces"][0]["panes"] = ["fixture"]
        with self.assertRaisesRegex(LayoutConfigError, "required path does not exist") as raised:
            self.load(raw)
        self.assertEqual(other, raised.exception.path)
        (self.root / "also-missing.txt").touch()
        self.assertEqual([str(self.python)], self.load(raw).panes[0]["command"])

    def test_readiness_dependencies_use_internal_ids_and_reject_cycles(self):
        raw = {"workspaces": [{"workspace": "Tools", "panes": [
            {"name": "Primary Name", "id": "fixed", "template": "fixture"},
            {"name": "Follower", "template": "fixture", "readyAfter": ["Primary Name"]},
        ]}]}
        self.assertEqual(["fixed"], self.load(raw).panes[1]["readyAfter"])
        raw["workspaces"][0]["panes"][0]["readyAfter"] = ["Follower"]
        with self.assertRaisesRegex(LayoutConfigError, "circular readyAfter"):
            self.load(raw)
        raw["workspaces"][0]["panes"][0]["readyAfter"] = ["unknown"]
        with self.assertRaisesRegex(LayoutConfigError, "unknown pane"):
            self.load(raw)

    def service_catalog(self):
        return {
            "variables": {"AGENTCHATTR_PORT": "9830"},
            "services": {
                "agentchattr": {
                    "check": {
                        "type": "httpJson",
                        "url": "http://127.0.0.1:${AGENTCHATTR_PORT}/api/ready",
                        "expect": {"service": "agentchattr", "ready": True},
                    },
                    "timeoutSeconds": 30,
                    "intervalSeconds": 0.5,
                },
                "another": {
                    "check": {"type": "httpJson", "url": "http://[::1]/ready", "expect": {"status": "ok"}},
                    "timeoutSeconds": 10,
                    "intervalSeconds": 1,
                },
            },
            "template_types": {"wrapper": {"requiresServices": ["another", "agentchattr", "another"]}},
            "pane_templates": {
                "agent": {"template_type": "wrapper", "executable": str(self.python), "cwd": "${APP}"},
                "console": {"executable": str(self.python), "cwd": "${APP}"},
            },
        }

    def load_service_catalog(self, catalog, panes):
        path = self.catalog.with_name("services.jsonc")
        path.write_text(json.dumps(catalog, indent=2), encoding="utf-8")
        return self.load({"template_file": "config/services.jsonc",
                          "workspaces": [{"workspace": "Tools", "panes": panes}]})

    def test_service_checks_resolve_from_inherited_recipes_and_add_pane(self):
        catalog = self.service_catalog()
        config = self.load_service_catalog(catalog, [
            {"template": "agent", "names": ["First", "Second"]},
            "console",
            {"name": "Ungated", "template": "agent", "requiresServices": []},
        ])
        expected = [
            {"name": "another", **catalog["services"]["another"]},
            {"name": "agentchattr", **catalog["services"]["agentchattr"]},
        ]
        expected[1]["check"]["url"] = "http://127.0.0.1:9830/api/ready"
        self.assertEqual(expected, config.panes[0]["requiresServices"])
        self.assertEqual(expected, config.panes[1]["requiresServices"])
        self.assertNotIn("requiresServices", config.panes[2])
        self.assertNotIn("requiresServices", config.panes[3])
        self.assertEqual(expected, config.catalog.resolve("agent", "Added")["requiresServices"])

    def test_service_checks_validate_catalog_and_pane_references(self):
        for key, value, message in (
            ("type", "tcp", "service check type"),
            ("url", "https://127.0.0.1/ready", "service check URL"),
            ("url", "http://example.com/ready", "service check URL"),
            ("url", "http://user@127.0.0.1/ready", "service check URL"),
            ("url", "http://[::1]bad/ready", "service check URL"),
            ("url", "http://127.0.0.1:0/ready", "service check URL"),
            ("url", "http://127.0.0.1:99999/ready", "service check URL"),
            ("url", "http://127.0.0.1/ready#fragment", "service check URL"),
            ("url", "http://127.0.0.1:${name}/ready", "only available in a pane recipe"),
            ("expect", [], "expected an object"),
            ("expect", {}, "must contain at least one JSON property"),
            ("intervalSeconds", 0, "finite positive number"),
            ("timeoutSeconds", True, "finite positive number"),
            ("timeoutSeconds", 10**309, "finite positive number"),
        ):
            with self.subTest(key=key, value=value):
                catalog = self.service_catalog()
                service = catalog["services"]["agentchattr"]
                target = service["check"] if key in service["check"] else service
                target[key] = value
                with self.assertRaisesRegex(LayoutConfigError, message) as raised:
                    self.load_service_catalog(catalog, ["console"])
                self.assertEqual(self.catalog.with_name("services.jsonc"), raised.exception.path)
                self.assertGreater(raised.exception.line, 1)

        catalog = self.service_catalog()
        catalog["services"]["invalid name"] = catalog["services"]["agentchattr"]
        with self.assertRaisesRegex(LayoutConfigError, "invalid service name"):
            self.load_service_catalog(catalog, ["console"])
        catalog["services"].pop("invalid name")
        unknown = {"name": "Unknown", "template": "agent", "requiresServices": ["missing"]}
        with self.assertRaisesRegex(LayoutConfigError, "unknown service 'missing'") as raised:
            self.load_service_catalog(catalog, [unknown])
        self.assertEqual(self.layout, raised.exception.path)
        catalog["template_types"]["wrapper"]["requiresServices"] = "agentchattr"
        with self.assertRaisesRegex(LayoutConfigError, "expected an array"):
            self.load_service_catalog(catalog, ["console"])

    def test_default_tiling_has_shared_geometry_in_declaration_order(self):
        fixture = Path(__file__).with_name("fixtures") / "tiling-geometry.json"
        cases = json.loads(fixture.read_text(encoding="utf-8"))
        for name, slots in cases.items():
            with self.subTest(name=name):
                ids = [f"p{i}" for i in range(len(slots), 0, -1)]
                panes = [{"template": "fixture", "names": ids}] if ids else []
                layout = self.load({"workspaces": [{"workspace": "Tools", "panes": panes}]}).workspaces[0]["layout"]
                self.assertEqual(ids, list(layout))
                self.assertEqual(slots, [[rect["x"], rect["y"], rect["w"], rect["h"]] for rect in layout.values()])

    def test_comment_preserving_layout_edit_and_round_trip(self):
        source = '\ufeff' + '''/* Keep the file header. */
{
  "profile": "generic", // Startup profile.
  "workspaces": [
    { "workspace": "Tools", // Inside the workspace.
      "panes": [
      "fixture", // A retained pane.
      { "name": "Individual", /* Inside the pane. */ "template": "fixture" },
      { "template": "fixture", "names": ["Old", /* Keep the group note. */ "Keep"] },
    ] },
    /* Unrelated workspace. */
    { "workspace": "Empty", "panes": [] },
  ],
}'''.replace("\n", "\r\n")
        self.layout.write_bytes(source.encode("utf-8"))
        cfg = self.load()
        self.assertEqual(source, cfg.source)
        self.assertEqual(source, serialize_layout(cfg, cfg.raw))
        edited = copy.deepcopy(cfg.raw)
        workspace = edited["workspaces"][0]
        workspace["workspace"] = "Renamed Tools"
        workspace["id"] = cfg.workspaces[0]["id"]
        workspace["panes"][1].update(name="Renamed Individual", id=cfg.panes[1]["id"])
        workspace["panes"][2]["names"].remove("Old")
        command = 'Write-Output "${env:USERNAME}"'
        workspace["panes"].append({"name": "New Name", "template": "fixture", "startupCommand": command})
        edited["settings"] = {"fontSize": 16}
        text = serialize_layout(cfg, edited)
        for comment in ("file header", "Startup profile", "retained pane", "group note", "Unrelated workspace",
                        "Inside the workspace", "Inside the pane"):
            self.assertIn(comment, text)
        self.assertTrue(text.startswith('\ufeff'))
        self.assertNotIn("\n", text.replace("\r\n", ""))
        reopened = self.load(source=text)
        self.assertEqual(edited, reopened.raw)
        self.assertEqual(cfg.workspaces[0]["id"], reopened.workspaces[0]["id"])
        self.assertEqual(cfg.panes[1]["id"], reopened.panes[1]["id"])
        self.assertEqual(command, reopened.panes[-1]["startupCommand"])
        self.assertEqual("New Name", reopened.panes[-1]["command"][2])
        self.assertEqual(source.encode("utf-8"), self.layout.read_bytes())
        edited["workspaces"].reverse()
        reordered = serialize_layout(reopened, edited)
        self.assertIn("Inside the workspace", reordered)
        self.assertIn("Inside the pane", reordered)
        self.assertEqual(edited, self.load(source=reordered).raw)
        workspace["panes"].append("not-a-template")
        with self.assertRaisesRegex(LayoutConfigError, "unknown pane template"):
            serialize_layout(cfg, edited)

    @unittest.skipUnless(os.name == "nt", "Windows shell environment")
    def test_catalog_environment_lookup_is_case_insensitive_on_windows(self):
        self.environ["fixture_python"] = self.environ.pop("FIXTURE_PYTHON")
        self.assertEqual(str(self.python), self.load({"workspaces": [
            {"workspace": "Tools", "panes": ["fixture"]},
        ]}).panes[0]["command"][0])
