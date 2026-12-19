import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from backend.config_defaults import load_defaults_document
from backend.layout_config import (
    Catalog,
    LayoutConfigError,
    auto_tile,
    load_layout,
    load_layout_identity,
    rebuild_layout,
    serialize_layout,
)
from backend.panes import Pane


class LayoutConfigTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[2]
        scratch = parent if parent.name.casefold() == "temp" else parent / "Temp"
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="termgrid-jsonc-", dir=scratch)))
        self.layout = self.root / "layout.jsonc"
        self.catalog = self.root / 'config' / 'default.template.jsonc'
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

    def load_catalog(self, catalog):
        path = self.root / "selected.jsonc"
        source = json.dumps(catalog, indent=2) if isinstance(catalog, dict) else catalog
        path.write_text(source, encoding="utf-8")
        return self.load({"template_file": path.name,
                          "workspaces": [{"workspace": "Tools", "panes": []}]}).catalog

    def test_web_workspaces_require_explicit_type_and_preserve_order(self):
        normal = {"workspace": "aiChat", "panes": []}
        room = {"workspace": "Room", "id": "chat", "type": "web", "url": "http://127.0.0.1", "port": "8765"}
        site = {"workspace": "Docs", "type": "web", "url": "https://example.org/docs"}
        for entry in (room, room | {"panes": []}):
            layout = self.load({"workspaces": [normal, entry, site], "activeWorkspace": "chat"})
            self.assertNotIn("type", layout.workspaces[0])
            self.assertEqual(layout.workspaces[1]["type"], "web")
            self.assertEqual(layout.workspaces[1]["url"], "http://127.0.0.1:8765")
            self.assertEqual(layout.workspaces[2]["url"], site["url"])
            self.assertEqual(layout.settings["activeWorkspaceId"], "chat")
            self.assertEqual(layout.panes, [])
        for invalid in ({"panes": ["fixture"]}, {"type": "aiChat"}, {"url": "file:///tmp"}, {"port": None}):
            with self.assertRaises(LayoutConfigError):
                self.load({"workspaces": [room | invalid]})
        with self.assertRaises(LayoutConfigError):
            self.load({"workspaces": [{"workspace": "Second", "type": "web"}]})

    def test_builder_is_a_configured_workspace(self):
        from types import SimpleNamespace

        from backend.web_workspace import frame_sources

        builder = {"id": "design", "workspace": "Design", "type": "webview2", "url": "termgrid://team-builder"}
        layout = self.load({"workspaces": [{"workspace": "Shell", "panes": []}, builder],
                            "activeWorkspace": "design"})
        self.assertEqual(layout.workspaces[1]["host"], "webview2")
        self.assertEqual(layout.settings["activeWorkspaceId"], "design")
        self.assertEqual(frame_sources(SimpleNamespace(config=layout), 8791), "'none'")
        for bad in ({"port": 80}, {"url": "termgrid://other"}, {"panes": ["fixture"]}):
            with self.assertRaises(LayoutConfigError):
                self.load({"workspaces": [builder | bad]})
        with self.assertRaises(LayoutConfigError):
            self.load({"workspaces": [builder, builder | {"workspace": "Other", "id": "other"}]})

    def test_explicit_hosts_for_pages_and_grids(self):
        for host in ("chrome", "webview2"):
            grid = {"workspace": "Tools", "type": host, "panes": []}
            page = {"workspace": "Chat", "type": host, "url": "http://localhost", "port": "8765"}
            tools, chat = self.load({"workspaces": [grid, page]}).workspaces
            self.assertEqual((tools["host"], chat["host"]), (host, host))
            self.assertNotIn("type", tools)
            self.assertEqual(chat["type"], "web")
            self.assertEqual(chat["url"], "http://localhost:8765")
            for bad in (grid | {"port": 80}, page | {"panes": ["fixture"]}, page | {"url": "file:///tmp"}):
                with self.assertRaises(LayoutConfigError):
                    self.load({"workspaces": [bad]})

    def test_catalog_factory_loads_shared_defaults(self):
        document = load_defaults_document(self.root)
        loaded = Catalog.load(self.catalog, self.root, self.environ, defaults_document=document)
        self.assertIn("fixture", loaded.templates)
        self.assertEqual(loaded.source, document.source)

    def test_optional_layout_fields_preserve_defaults_and_located_errors(self):
        raw = {"workspaces": [{"workspace": "Tools", "panes": []}]}
        layout = self.load(raw)
        self.assertIsNone(layout.port)
        self.assertIs(layout.keep_running_without_browser, False)
        self.assertEqual(layout.settings["activeWorkspaceId"], layout.workspaces[0]["id"])

        for key, value, message in (
            ("port", True, "port must be an integer between 1 and 65535"),
            ("port", None, "port must be an integer between 1 and 65535"),
            ("port", 65536, "port must be an integer between 1 and 65535"),
            ("keep_running_without_browser", 1, "keep_running_without_browser must be a boolean"),
            ("activeWorkspace", None, "activeWorkspace must reference a workspace ID"),
        ):
            with self.subTest(key=key, value=value):
                source = json.dumps({key: value, **raw}, indent=2)
                with self.assertRaises(LayoutConfigError) as raised:
                    self.load(source=source)
                error = raised.exception
                self.assertEqual((error.path, error.line, error.column), (self.layout, 2, len(key) + 7))
                self.assertEqual(error.message, f"{key}: {message}")

    def test_layout_variables_use_layout_scope_without_changing_recipe_bindings(self):
        self.environ.update(BUILD_LABEL="catalog fallback", SELECTED_CATALOG="selected.jsonc")
        catalog = self.root / "selected.jsonc"
        catalog.write_text(json.dumps({
            "variables": {
                "recipe_label": "${BUILD_LABEL}",
                "SELECTED_CATALOG": "unused-other.jsonc",
                "catalog_value": "catalog",
            },
            "pane_templates": {"fixture": {
                "executable": "${FIXTURE_PYTHON}", "args": ["${recipe_label}", "${name}", "${job_title}"],
            }},
        }), encoding="utf-8")
        raw = {
            "selected": "${SELECTED_CATALOG}",
            "BUILD_LABEL": "${catalog_value} layout",
            "pane_name": "Layout Pane",
            "profile_name": "sample-profile",
            "profile": "${profile_name}",
            "config_file": "./${selected}",
            "settings": {"label": "${BUILD_LABEL}", "catalog": "${selected}", "literal": "$${BUILD_LABEL}"},
            "workspaces": [{"workspace": "${BUILD_LABEL}", "panes": [
                {"template": "fixture", "names": ["${pane_name}"], "job_title": "Builder",
                 "env": {"LABEL": "${BUILD_LABEL} / ${name} / ${job_title}"},
                 "startupCommand": "shell ${literal-source}"},
            ]}],
        }
        layout = self.load(raw)
        self.assertEqual(layout.catalog.path, catalog)
        self.assertEqual(layout.catalog_selector, "./selected.jsonc")
        self.assertEqual(layout.profile, "sample-profile")
        self.assertEqual(layout.settings["label"], "catalog layout")
        self.assertEqual(layout.settings["catalog"], "selected.jsonc")
        self.assertEqual(layout.settings["literal"], "${BUILD_LABEL}")
        pane, = layout.panes
        self.assertEqual(pane["env"]["LABEL"], "catalog layout / Layout Pane / Builder")
        self.assertEqual(pane["command"][1:], ["catalog fallback", "Layout Pane", "Builder"])
        self.assertEqual(pane["startupCommand"], "shell ${literal-source}")
        self.assertEqual(layout.raw, raw)

    def test_runtime_edit_can_remove_the_last_reference_to_a_startup_variable(self):
        raw = {
            "label": "Startup Workspace",
            "workspaces": [{"workspace": "${label}", "panes": []}],
        }
        layout = self.load(raw)
        original = self.layout.read_bytes()
        edit = raw | {"workspaces": [{"workspace": "Session Workspace", "panes": []}]}
        updated = rebuild_layout(layout, edit)
        self.assertEqual(updated.workspaces[0]["name"], "Session Workspace")
        self.assertEqual(updated.raw["label"], "Startup Workspace")
        self.assertEqual(self.layout.read_bytes(), original)

    def test_literal_values_do_not_make_declarations_reachable(self):
        raw = {
            "spelling": "unused",
            "settings": {"literal": "$${spelling}"},
            "workspaces": [{"workspace": "Tools", "panes": [
                {"template": "fixture", "name": "Tool", "startupCommand": "echo ${spelling}"},
            ]}],
        }
        layout = self.load(raw)
        self.assertEqual(layout.settings["literal"], "${spelling}")
        self.assertEqual(layout.panes[0]["startupCommand"], "echo ${spelling}")

    def test_catalog_recipes_cannot_refer_to_layout_variables(self):
        raw = {
            "layout_only": "workspace",
            "template_file": "selected.jsonc",
            "workspaces": [{"workspace": "${layout_only}", "panes": []}],
        }
        catalog = self.root / "selected.jsonc"
        catalog.write_text(json.dumps({"pane_templates": {
            "fixture": {"executable": "${FIXTURE_PYTHON}", "args": ["${layout_only}"]},
        }}), encoding="utf-8")
        with self.assertRaisesRegex(LayoutConfigError, "unknown variable 'layout_only'") as error:
            self.load(raw)
        self.assertEqual(error.exception.path, catalog)

    def test_string_expansion_keeps_types_keys_and_inserted_text(self):
        self.environ.update(TG_CATALOG="selected.jsonc", TG_PANE="Techno", TG_ARG="two words",
                            TG_RAW="${APP}", BASE="shadowed")
        self.environ["TG-LEGACY"] = "legacy value"
        catalog = self.root / "selected.jsonc"
        catalog.write_text(json.dumps({
            "variables": {"BASE": "role", "CHAIN": "${BASE}-ready"},
            "template_types": {"parent": {"executable": "${FIXTURE_PYTHON}"}},
            "pane_templates": {"fixture": {"template_type": "${TG_TYPE}", "args": [
                "${TG_ARG}", "$name", "$${CHAIN}", "${CHAIN}", "${TG_RAW}", "${TG-LEGACY}",
            ], "startupCommand": "echo ${name}"}},
        }), encoding="utf-8")
        self.environ["TG_TYPE"] = "parent"
        raw = {
            "template_file": "${APP}/${TG_CATALOG}",
            "startup_cmd": ["${FIXTURE_PYTHON}", "${TG_ARG}"],
            "settings": {"nested": {"${literalKey}": ["${TG_RAW}", 42, True, None]}},
            "workspaces": [{"workspace": "Tools", "panes": [
                {"template": "fixture", "names": ["${TG_PANE}", "Raver"]},
            ]}],
        }
        loaded = self.load(raw)
        self.assertEqual(("Techno", "Raver"), tuple(pane["title"] for pane in loaded.panes))
        self.assertEqual([str(self.python), "two words", "$name", "${CHAIN}", "role-ready", "${APP}", "legacy value"],
                         loaded.panes[0]["command"])
        self.assertEqual("echo ${name}", loaded.panes[1]["startupCommand"])
        self.assertEqual((str(self.python), "two words"), loaded.startup_cmd)
        self.assertEqual({"${literalKey}": ["${APP}", 42, True, None]}, loaded.settings["nested"])
        self.assertEqual(raw, loaded.raw)
        self.assertEqual(loaded.source, serialize_layout(loaded, loaded.raw))

    def test_environment_values_are_opaque_in_pane_name_and_errors(self):
        self.environ.update(TG_NAME="${APP}", TG_EXE="SYNTHETIC-PRIVATE-MARKER.exe")
        pane = {"template": "fixture", "name": "${TG_NAME}"}
        loaded = self.load({"workspaces": [{"workspace": "Tools", "panes": [pane]}]})
        self.assertEqual("${APP}", loaded.panes[0]["title"])
        self.assertEqual("${APP}", loaded.panes[0]["command"][2])
        pane["executable"] = "${TG_EXE}"
        with self.assertRaisesRegex(LayoutConfigError, r"panes\.0\.executable: executable not found") as raised:
            self.load({"workspaces": [{"workspace": "Tools", "panes": [pane]}]})
        self.assertNotIn("SYNTHETIC-PRIVATE-MARKER", str(raised.exception))

    def test_pane_job_title_is_local_and_uses_legacy_lookup_when_undeclared(self):
        catalog = {
            "variables": {"job_title": "Legacy", "Global": "${job_title}"},
            "template_types": {"base": {"executable": "${FIXTURE_PYTHON}", "env": {"TITLE": "${job_title}"}}},
            "pane_templates": {"fixture": {
                "template_type": "base", "args": ["--role", "Worker", "${job_title} notes", "$${job_title}"],
                "label": "${name} / ${job_title}", "startupCommand": "echo ${job_title} $${job_title}",
            }},
        }
        self.load_catalog(catalog)
        profile = {
            "template_file": "selected.jsonc", "startup_cmd": ["${FIXTURE_PYTHON}", "${job_title}", "${Global}"],
            "workspaces": [{"workspace": "Agents", "panes": [
                {"name": "First", "template": "fixture", "job_title": "Tech"},
                {"name": "Second", "template": "fixture"},
                {"names": ["Third", "Fourth"], "template": "fixture", "job_title": "Backup"},
            ]}],
        }
        loaded = self.load(profile)
        for pane, title in zip(loaded.panes, ["Tech", "Legacy", "Backup", "Backup"], strict=True):
            self.assertEqual(["--role", "Worker", f"{title} notes", "${job_title}"], pane["command"][1:])
            self.assertEqual(f"{pane['title']} / {title}", pane["label"])
            self.assertEqual(title, pane["env"]["TITLE"])
            self.assertEqual("echo ${job_title} $${job_title}", pane["startupCommand"])
        self.assertEqual((str(self.python), "Legacy", "Legacy"), loaded.startup_cmd)
        self.assertEqual(loaded.source, serialize_layout(loaded, profile))
        self.assertEqual("Added / Reviewer", loaded.catalog.resolve(
            "fixture", "Added", overrides={"job_title": "Reviewer"},
        )["label"])

        first = profile["workspaces"][0]["panes"][0]
        for invalid in ("../Outside", "--flag", "with spaces", "CON", "rules", "Worker8", "${APP}", None):
            with self.subTest(value=invalid), self.assertRaisesRegex(LayoutConfigError, r"panes\.0\.job_title"):
                first["job_title"] = invalid
                self.load(profile)

    def test_job_title_metadata_uses_effective_fields_and_transitive_catalog_variables(self):
        catalog = self.load_catalog({
            "variables": {"job_title": "Legacy", "ALIAS": "${job_title}", "NESTED": "${ALIAS}"},
            "template_types": {"base": {"executable": "${FIXTURE_PYTHON}", "args": ["${job_title}"]}},
            "pane_templates": {
                "inherited": {"template_type": "base"},
                "overridden": {"template_type": "base", "args": ["fixed"]},
                "indirect": {"template_type": "base", "args": ["${NESTED}"]},
                "literal": {"template_type": "base", "args": ["$${job_title}"],
                            "startupCommand": "echo ${job_title}"},
            },
        })
        self.assertEqual({"inherited": True, "overridden": False, "indirect": True, "literal": False},
                         {recipe["id"]: recipe["usesJobTitle"] for recipe in catalog.metadata})
        self.assertEqual(["Legacy"], catalog.resolve("indirect", "Fixture")["command"][1:])

    def test_shell_command_is_literal_through_inheritance_save_and_handoff(self):
        inherited = 'Write-Output "${name} $${name} ${env:PATH} ${UNKNOWN}"\r\n# ${'
        override = 'echo %TEMP% ${name} $${name} ${UNKNOWN}'
        self.catalog.write_text(json.dumps({
            **self.defaults,
            "template_types": {"shell": {"executable": "${FIXTURE_PYTHON}", "role": "shell",
                                         "shellType": "powershell", "startupCommand": inherited}},
            "pane_templates": {"fixture": {"template_type": "shell"}},
        }), encoding="utf-8")
        (self.root / "selected.jsonc").write_text(
            '{"extends":{"pane_templates":["fixture"]}}', encoding="utf-8",
        )
        opened = self.load({
            "template_file": "selected.jsonc",
            "workspaces": [{"workspace": "Tools", "panes": [
                "fixture",
                {"name": "Cmd", "template": "fixture", "shellType": "cmd", "startupCommand": override},
            ]}],
        })
        self.assertFalse(opened.catalog.metadata[0]["usesPaneName"])
        edited = opened.raw | {"settings": {"fontSize": 16}}
        saved = self.load(source=serialize_layout(opened, edited))
        self.assertEqual(opened.raw["workspaces"], saved.raw["workspaces"])
        powershell, cmd = [Pane(definition, None) for definition in saved.panes]
        self.assertEqual(inherited, powershell.snapshot()["shellConfig"]["command"])
        self.assertEqual(["-Command", inherited], powershell.terminal_launch()[0][-2:])
        self.assertEqual(override, cmd.snapshot()["shellConfig"]["command"])
        self.assertEqual(override, cmd.terminal_launch()[1]["TERMGRID_CMD_RAW"])

    def test_catalog_extends_imports_only_selected_recipes_and_transitive_dependencies(self):
        catalog = self.load_catalog({"extends": {"pane_templates": ["fixture"]}})
        self.assertEqual(["fixture"], list(catalog.templates))
        self.assertEqual(["fixture"], [item["id"] for item in catalog.metadata])
        self.assertEqual({"child", "base"}, catalog.types.keys())
        self.assertEqual({"BASE", "EXE"}, catalog.variables.keys())
        pane = catalog.resolve("fixture", "Example")
        self.assertEqual([str(self.python), "--name", "Example", "literal // comment", ""], pane["command"])
        self.assertEqual({"ONE": "child"}, pane["env"])
        self.assertEqual(str(self.root), pane["cwd"])

    def test_catalog_extends_array_selection_allows_whole_local_replacements(self):
        catalog = self.load_catalog({
            "extends": {"pane_templates": ["fixture", "spare"]},
            "template_types": {"base": {"executable": "${FIXTURE_PYTHON}"}},
            "pane_templates": {"spare": {"executable": "${FIXTURE_PYTHON}", "label": "Local"}},
        })
        self.assertNotIn("ptyBridge", catalog.templates["fixture"])
        self.assertEqual({"executable": "${FIXTURE_PYTHON}", "label": "Local"}, catalog.templates["spare"])
        self.assertEqual({}, catalog.variables)

    def test_catalog_extends_appends_inherited_templates_after_local_templates(self):
        catalog = self.load_catalog({
            "extends": {"pane_templates": ["fixture", "spare"]},
            "pane_templates": {
                "local": {"executable": "${FIXTURE_PYTHON}"},
                "spare": {"executable": "${FIXTURE_PYTHON}", "label": "Local spare"},
            },
        })
        self.assertEqual(["local", "spare", "fixture"], list(catalog.templates))
        self.assertEqual(["local", "spare", "fixture"], [item["id"] for item in catalog.metadata])
        self.assertEqual("Local spare", catalog.metadata[1]["label"])

    def test_catalog_extends_recipe_overrides_are_shallow_and_keep_type_chain(self):
        catalog = self.load_catalog({"extends": {
            "pane_templates": {"fixture": {"label": "Custom", "args": ["replacement"]}},
            "template_types": {"child": {"env": {"TWO": "override"}}},
        }})
        self.assertEqual("Custom", catalog.metadata[0]["label"])
        pane = catalog.resolve("fixture", "Example")
        self.assertEqual([str(self.python), "replacement"], pane["command"])
        self.assertEqual({"TWO": "override"}, pane["env"])
        self.assertTrue(pane["ptyBridge"])
        array_form = self.load_catalog({"extends": {"pane_templates": ["fixture"]}})
        empty_object = self.load_catalog({"extends": {"pane_templates": {"fixture": {}}}})
        self.assertEqual(array_form.templates, empty_object.templates)
        self.assertEqual(array_form.metadata, empty_object.metadata)

    def test_optional_metadata_is_preserved_and_reads_are_remembered(self):
        catalog = self.load_catalog({"extends": {
            "template_types": {"base": {"futureOption": {"value": "${unknown}"}}},
            "pane_templates": ["fixture"],
        }})
        self.assertNotIn("futureOption", catalog.resolve("fixture", "Example"))
        template = catalog.templates["fixture"]
        self.assertIn("futureOption", template.unread_keys())
        self.assertEqual(template.get("futureOption"), {"value": "${unknown}"})
        self.assertNotIn("futureOption", self.load_catalog({
            "pane_templates": {"fixture": {"executable": "test.exe", "futureOption": False}}
        }).templates["fixture"].unread_keys())

        raw = {"extra": {"nested": 1}, "settings": {"futureTheme": "a"},
               "workspaces": [{"workspace": "Tools", "futureLayout": 4, "panes": [
                   {"template": "fixture", "name": "Tool", "metadata": ["${missing}"]}]}]}
        config = self.load(raw)
        rebuilt = rebuild_layout(config, raw | {"port": 1234})
        self.assertEqual(rebuilt.raw, raw | {"port": 1234})
        self.assertNotIn("metadata", rebuilt.panes[0])
        with self.assertRaisesRegex(LayoutConfigError, "invalid setting name"):
            self.load(raw | {"settings": {"bad name": 1}})

    def test_catalog_extends_imports_stock_variables_used_by_overrides_and_services(self):
        defaults = {"min_port": 8791, "max_port": 8800, "settings": {}}
        defaults.update(
            variables={"CHAIN": "${VALUE}", "VALUE": "stock", "PORT": "8111",
                       "EXPLICIT": "selected", "UNUSED": "${UNDEFINED}"},
            pane_templates={"selected": {"executable": "${FIXTURE_PYTHON}"}},
            services={"ready": {"check": {"type": "httpJson", "url": "http://127.0.0.1:${PORT}/ready",
                                          "expect": {"ok": True}}, "timeoutSeconds": 1, "intervalSeconds": 1}},
        )
        self.catalog.write_text(json.dumps(defaults), encoding="utf-8")
        catalog = self.load_catalog({
            "extends": {"pane_templates": {"selected": {"args": ["${CHAIN}"], "requiresServices": ["ready"]}},
                        "services": ["ready"], "variables": ["EXPLICIT"]},
            "variables": {"VALUE": "local"},
        })
        self.assertEqual({"CHAIN", "VALUE", "PORT", "EXPLICIT"}, catalog.variables.keys())
        pane = catalog.resolve("selected", "Example")
        self.assertEqual([str(self.python), "local"], pane["command"])
        self.assertEqual("http://127.0.0.1:8111/ready", catalog._services["ready"]["check"]["url"])

    def test_catalog_extends_errors_point_to_selected_catalog(self):
        cases = (
            ({"extends": []}, "expected an object"),
            ({"extends": {"unknown": []}}, "unknown extends section 'unknown'"),
            ({"extends": {"pane_templates": "fixture"}}, "expected an array or an object"),
            ({"extends": {"variables": {}}}, "expected an array"),
            ({"extends": {"services": [1]}}, "expected text"),
            ({"extends": {"pane_templates": ["missing"]}},
             "extends.pane_templates: 'missing' is not defined in config/default.template.jsonc"),
            ({"extends": {"pane_templates": ["fixture", "fixture"]}}, "duplicate name 'fixture' in extends.pane_templates"),
            ({"extends": {"pane_templates": {"fixture": []}}}, "expected an object"),
            ({"extends": {"pane_templates": {"fixture": {"template_type": "base"}}}},
             "template_type cannot be overridden in extends"),
            ({"extends": {"template_types": {"base": {"bad name": 1}}}}, "invalid setting name"),
            ({"extends": {"pane_templates": {"fixture": {"args": "invalid"}}}}, "expected an array"),
            ({"extends": {"pane_templates": {"fixture": {}}}, "pane_templates": {"fixture": {}}},
             "'fixture' is both overridden in extends and defined locally"),
            ({"extends": {"template_types": {"base": {}}}, "template_types": {"base": {}}},
             "'base' is both overridden in extends and defined locally"),
            ({"extends": {"pane_templates": ["fixture"]}, "pane_templates": {"fixture": {}}},
             "missing required field 'executable'"),
        )
        for config, message in cases:
            with self.subTest(config=config):
                with self.assertRaises(LayoutConfigError) as raised:
                    self.load_catalog(config)
                error = raised.exception
                self.assertIn(message, error.message)
                self.assertEqual(self.root / "selected.jsonc", error.path)
                self.assertGreaterEqual(error.line, 2)
                self.assertGreater(error.column, 1)
                self.assertIn(f"selected by 'template_file' field at {self.layout}:2:20", error.message)

    def test_catalog_extends_stock_errors_keep_stock_locations(self):
        for recipe, message in (({}, "missing required field 'executable'"),
                                ({"executable": False}, "expected an object")):
            with self.subTest(recipe=recipe):
                self.catalog.write_text(
                    '{"min_port":8791,"max_port":8800,"settings":{},\n  "pane_templates": {"stock": '
                    + json.dumps(recipe) + '}}', encoding="utf-8",
                )
                with self.assertRaisesRegex(LayoutConfigError, message) as raised:
                    self.load_catalog({"extends": {"pane_templates": {"stock": {"label": "Override"}}}})
                error = raised.exception
                self.assertEqual((self.catalog, 2, 31 if not recipe else 46), (error.path, error.line, error.column))
                self.assertIn(f"selected by 'template_file' field at {self.layout}:2:20", error.message)

    def test_extends_is_rejected_in_shared_defaults(self):
        self.catalog.write_text('{"min_port":8791,"max_port":8800,"settings":{},\n  "extends": {}}', encoding="utf-8")
        with self.assertRaisesRegex(LayoutConfigError, "extends is not allowed in config/default.template.jsonc") as raised:
            self.load({"workspaces": [{"workspace": "Tools", "panes": []}]})
        self.assertEqual((self.catalog, 2, 14), (raised.exception.path, raised.exception.line, raised.exception.column))
        catalog = self.root / "selected.jsonc"
        catalog.write_text('{"pane_templates": {}}', encoding="utf-8")
        self.layout.write_text('{"template_file": "selected.jsonc", "workspaces": []}', encoding="utf-8")
        with self.assertRaisesRegex(LayoutConfigError, "extends is not allowed in config/default.template.jsonc") as raised:
            load_layout(self.layout, root=self.root, environ=self.environ)
        self.assertEqual((self.catalog, 2, 14), (raised.exception.path, raised.exception.line, raised.exception.column))
        self.assertEqual("extends is not allowed in config/default.template.jsonc", raised.exception.message)

    def test_catalog_extends_loads_from_portable_copy(self):
        self.load_catalog({"extends": {"pane_templates": ["fixture"]}})
        portable = self.root / "portable"
        shutil.copytree(self.catalog.parent, portable / "config")
        for path in (self.layout, self.root / "selected.jsonc"):
            shutil.copy2(path, portable / path.name)
        loaded = load_layout(portable / self.layout.name, root=portable, environ=self.environ)
        pane = loaded.catalog.resolve("fixture", "Example")
        self.assertEqual(str(portable), pane["cwd"])
        self.assertEqual([str(self.python), "--name", "Example", "literal // comment", ""], pane["command"])

    def test_missing_generic_layouts_do_not_alias_default(self):
        (self.root / "default.jsonc").write_text('{"workspaces":[{"workspace":"Default","panes":[]}]}',
                                                 encoding="utf-8")
        for filename in ("generic.json", "generic.jsonc"):
            path = self.root / filename
            with self.subTest(path=path):
                with self.assertRaises(LayoutConfigError) as identity_error:
                    load_layout_identity(path)
                with self.assertRaises(LayoutConfigError) as layout_error:
                    load_layout(path, root=self.root, defaults=self.defaults)
                for error in (identity_error.exception, layout_error.exception):
                    self.assertEqual((path, 1, 1), (error.path, error.line, error.column))

    def test_inherited_recipe_groups_preserve_argv_and_defaults(self):
        cfg = self.load({"profile": "generic", "settings": {"fontSize": 18}, "keep_running_without_browser": True,
                         "workspaces": [{"workspace": "Tools", "panes": [
                             "fixture", {"template": "fixture", "names": ["Big Bird 1", "Unit 2"], "autoStart": False},
                         ]}, {"workspace": "Empty", "panes": []}]})
        self.assertIsNone(cfg.port)
        self.assertEqual(self.root / 'logs' / 'runtime' / 'generic', cfg.data_dir)
        self.assertTrue(cfg.keep_running_without_browser)
        self.assertNotIn("saveLayoutOnEdit", cfg.settings)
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
            (('{\n  "workspaces": [{"workspace":"Empty","panes":[]}],\n'
              '  "settings": {"saveLayoutOnEdit": "no"}\n}'), 3, "Remove saveLayoutOnEdit"),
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
        raw = {"template_file": other.name, "workspaces": [{"workspace": "Tools", "panes": []}]}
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
            "variables": {"AICHAT_PORT": "9830"},
            "services": {
                "aichat": {
                    "check": {
                        "type": "httpJson",
                        "url": "http://127.0.0.1:${AICHAT_PORT}/api/ready",
                        "expect": {"service": "aichat", "ready": True},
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
            "template_types": {"wrapper": {"requiresServices": ["another", "aichat", "another"]}},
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
            {"name": "aichat", **catalog["services"]["aichat"]},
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
                service = catalog["services"]["aichat"]
                target = service["check"] if key in service["check"] else service
                target[key] = value
                with self.assertRaisesRegex(LayoutConfigError, message) as raised:
                    self.load_service_catalog(catalog, ["console"])
                self.assertEqual(self.catalog.with_name("services.jsonc"), raised.exception.path)
                self.assertGreater(raised.exception.line, 1)

        catalog = self.service_catalog()
        catalog["services"]["invalid name"] = catalog["services"]["aichat"]
        with self.assertRaisesRegex(LayoutConfigError, "invalid service name"):
            self.load_service_catalog(catalog, ["console"])
        catalog["services"].pop("invalid name")
        unknown = {"name": "Unknown", "template": "agent", "requiresServices": ["missing"]}
        with self.assertRaisesRegex(LayoutConfigError, "unknown service 'missing'") as raised:
            self.load_service_catalog(catalog, [unknown])
        self.assertEqual(self.layout, raised.exception.path)
        catalog["template_types"]["wrapper"]["requiresServices"] = "aichat"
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

    def test_workspace_layout_options_use_located_validation(self):
        for key, value in [
            ("layoutStyle", "diagonal"), ("layoutStyle", None),
            ("minColumnWidthPx", True), ("minColumnWidthPx", 0),
            ("minRowHeightPx", -1), ("minRowHeightPx", 220.5),
            ("minRowHeightPx", 2**53),
        ]:
            location = rf"layout\.jsonc:\d+:\d+: {key}"
            with self.subTest(key=key, value=value), self.assertRaisesRegex(LayoutConfigError, location):
                self.load({"workspaces": [{"workspace": "Tools", "panes": [], key: value}]})

    @unittest.skipUnless(os.name == "nt", "Windows shell environment")
    def test_catalog_environment_lookup_is_case_insensitive_on_windows(self):
        self.environ["fixture_python"] = self.environ.pop("FIXTURE_PYTHON")
        self.assertEqual(str(self.python), self.load({"workspaces": [
            {"workspace": "Tools", "panes": ["fixture"]},
        ]}).panes[0]["command"][0])
