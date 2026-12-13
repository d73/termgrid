"""Resolve a JSONC layout and its launch recipes without starting or writing anything."""

import json
import ntpath
import os
import re
import shutil
from dataclasses import dataclass, field, replace
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK
from sys import float_info
from typing import NotRequired, TypedDict, cast
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from backend.config_defaults import load_defaults_document
from backend.config_expansion import (
    DEFER_PANE_VALUE, IDENTIFIER, EnvironmentText, environment, expand, external_variable, tokens,
)
from backend.jsonc import Document, Node, child, identity, patch
from backend.jsonc import LayoutConfigError as LayoutConfigError  # noqa: PLC0414 - public re-export
from backend.paths import (
    app_root, layout_catalog_path, profile_data_dir, resolve_catalog_path, shared_defaults_path, static_root,
)

ID = re.compile(r"[A-Za-z0-9_-]{1,48}\Z")
ROLE_STEM = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
WORKER_TITLE_ALIAS = re.compile(r"Worker[1-8]\Z")
BADGE_ICON_FILE = re.compile(r"assets/badges/[A-Za-z0-9_-]+\.svg")
BOOLEANS = {"autoStart", "ptyBridge", "elevated", "other", "configuredShell", "configurable", "paneWorkspace"}
TEXT = {"cwd", "role", "kind", "label", "icon", "shellType", "startupCommand"}
RECIPE_FIELDS = BOOLEANS | TEXT | {
    "executable", "args", "pathPrepend", "env", "readyAfter", "readyTimeout", "requires", "requiresServices", "badge",
    "instructions",
}
CATALOG_SECTIONS = ("variables", "template_types", "pane_templates", "services")
LAYOUT_SELECTORS = {"template_file", "config_file"}
LAYOUT_FIELDS = LAYOUT_SELECTORS | {
    "profile", "port", "workspaces", "settings", "activeWorkspace", "keep_running_without_browser", "startup_cmd",
    "dchatroom_rules_file",
}
RESERVED_LAYOUT_VARIABLES = {"APP", "name", "job_title"}


@dataclass(frozen=True)
class Field:
    document: Document
    node: Node
    trail: tuple = field(default=(), kw_only=True)

    @property
    def value(self):
        return self.node.value

    def at(self, key):
        return Field(self.document, child(self.node, key), trail=(*self.trail, key))

    def error(self, message):
        if self.trail:
            message = ".".join(map(str, self.trail)) + ": " + message
        return self.document.error(message, self.node.start)

    @property
    def deferred(self):
        return isinstance(self.node, ExpandedString) and self.node.deferred

    def describe(self, value):
        return "(expanded environment value)" if isinstance(self.value, EnvironmentText) else str(value)

    def members(self):
        if not isinstance(self.value, dict):
            raise self.error("expected an object")
        return {key: self.at(key) for key in self.node.children}

    def elements(self):
        if not isinstance(self.value, list):
            raise self.error("expected an array")
        return [Field(self.document, entry.node, trail=(*self.trail, index))
                for index, entry in enumerate(self.node.children)]

    def text(self, *, allow_empty=False, multiline=False):
        value = self.value
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise self.error("expected text" if allow_empty else "expected nonempty text")
        if "\0" in value or (not multiline and any(ord(char) < 32 for char in value)):
            raise self.error("text contains a control character")
        return value


@dataclass
class ExpandedString(Node):
    deferred: bool = False


def resolve_field(location, lookup):
    """Resolve value nodes while keeping their authored source ranges and literal keys."""
    value = location.value
    if isinstance(value, str):
        if "${" not in value:
            return location
        value, deferred = expand(value, lambda key: lookup(key, location), location.error)
        return replace(location, node=ExpandedString(value, location.node.start, location.node.end, deferred=deferred))
    if isinstance(value, dict):
        fields = {key: resolve_field(item, lookup) for key, item in location.members().items()}
        children = {key: replace(entry, node=fields[key].node) for key, entry in location.node.children.items()}
        value = {key: item.value for key, item in fields.items()}
    elif isinstance(value, list):
        fields = [resolve_field(item, lookup) for item in location.elements()]
        children = [replace(entry, node=item.node) for entry, item in zip(location.node.children, fields, strict=True)]
        value = [item.value for item in fields]
    else:
        return location
    return Field(location.document, replace(location.node, value=value, children=children), trail=location.trail)


@dataclass(frozen=True)
class ExtendedRecipe(Field):
    overrides: dict

    def members(self):
        return super().members() | self.overrides


def section_members(fields, section):
    return fields[section].members() if section in fields else {}


def variable_references(location, *, skip=None):
    if skip is not None and skip(location.trail):
        return
    value = location.value
    if isinstance(value, str):
        yield from (key for _, key, escaped in tokens(value, location.error) if key is not None and not escaped)
    elif isinstance(value, dict):
        for item in location.members().values():
            yield from variable_references(item, skip=skip)
    elif isinstance(value, list):
        for item in location.elements():
            yield from variable_references(item, skip=skip)


def check_keys(fields, allowed):
    for key, location in fields.items():
        if key not in allowed:
            raise location.error(f"unknown field {key!r}")


def require(fields, key, parent):
    if key not in fields:
        raise parent.error(f"missing required field {key!r}")
    return fields[key]


def optional[T, D](fields: dict[str, Field], key: str, expected_type: type[T], default: D, *, error: str) -> T | D:
    """Read a present field with a located type error, or return its default."""
    location = fields.get(key)
    if location is None:
        return default
    value = location.value
    if not isinstance(value, expected_type) or (expected_type is int and type(value) is bool):
        raise location.error(error)
    return value


def resolve_path(value, base):
    path = Path(value)
    return (base / path).resolve()


def reserved_windows_name(name):
    return ntpath.isreserved(name) if hasattr(ntpath, "isreserved") else PureWindowsPath(name).is_reserved()


def valid_role_stem(stem):
    return (ROLE_STEM.fullmatch(stem) is not None and stem.casefold() != "rules"
            and not reserved_windows_name(f"{stem}.md"))


def pane_job_title(location):
    if location is None:
        return None
    value = location.text()
    if not valid_role_stem(value) or WORKER_TITLE_ALIAS.fullmatch(value):
        raise location.error("job_title must be a safe role Markdown stem outside the reserved Worker1–Worker8 aliases")
    return location


def pane_workspace_paths(root, name, cwd, location):
    if (reserved_windows_name(name) or name in {".", ".."} or name.endswith((" ", "."))
            or any(char in name for char in '<>:"/\\|?*')
            or name.casefold() == "scratch" or "\x7f" in name):
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else repr(name)
        raise location.error(f"invalid pane workspace folder name: {shown}")
    temp_root = root.parent / "Temp"
    workspace = temp_root / name
    if cwd != workspace:
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else workspace
        raise location.error(f"pane workspace must use {shown}")
    scratch_root = temp_root / "Scratch"
    return temp_root, workspace, scratch_root, scratch_root / name


def check_workspace_directory(path, location, *, create=False):
    if create:
        try:
            path.mkdir(exist_ok=True)
        except OSError as exc:
            raise location.error(f"could not create pane workspace directory {path}: {exc}") from exc
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
        raise location.error(f"pane workspace directory cannot be a symlink or junction: {path}")
    if not S_ISDIR(info.st_mode):
        raise location.error(f"working directory is not a directory: {path}")
    if path.resolve() != path:
        raise location.error(f"pane workspace directory cannot use a filesystem alias: {path}")
    return True


def make_id(name, category):
    if category == "pane" and ID.fullmatch(name):
        return name
    return f"{category}-{uuid5(NAMESPACE_URL, f'termgrid:{category}:{name}').hex}"


def validate_id(location):
    value = location.text()
    if not ID.fullmatch(value):
        raise location.error("ID must contain 1–48 letters, digits, underscores or hyphens")
    return value


def validate_service_url(url, location):
    if re.search(r"[^\x21-\x7e]|[\\#]", url):
        raise location.error("service check URL contains an invalid character or fragment")
    try:
        parts = urlsplit(url)
        loopback = ip_address(parts.hostname or "").is_loopback
        port = parts.port
    except ValueError as error:
        raise location.error("service check URL must use a numeric loopback address and a valid port") from error
    if (parts.scheme != "http" or not loopback or port == 0
            or not re.fullmatch(r"(?:\[[0-9a-fA-F:.]+\]|[0-9.]+)(?::[0-9]+)?", parts.netloc)):
        raise location.error("service check URL must use HTTP and a numeric loopback address without credentials")


def auto_tile(ids):
    """Match the browser's default 12-column grid."""
    count = len(ids)
    cols = count if count <= 3 else 2 if count == 4 else 3 if count <= 6 else 4
    if not cols:
        return {}
    rows = (count + cols - 1) // cols
    result = {}
    for index, pane_id in enumerate(ids):
        row, col = divmod(index, cols)
        row_cols = cols if count > 16 else min(cols, count - row * cols)
        left, right = col * 12 // row_cols, (col + 1) * 12 // row_cols
        top, bottom = (row * 3, (row + 1) * 3) if count > 16 else (row * 12 // rows, (row + 1) * 12 // rows)
        result[pane_id] = {"x": left, "y": top, "w": right - left, "h": bottom - top}
    return result


def layout_identity(field, value):
    # A rename can turn a derived ID into an explicit one. Both forms represent the same source entry.
    if field == "workspaces" and isinstance(value, dict) and isinstance(value.get("workspace"), str):
        entry_id = value.get("id")
        return "workspace", entry_id if isinstance(entry_id, str) else make_id(value["workspace"], "workspace")
    if field == "panes":
        if isinstance(value, str):
            return "pane", make_id(value, "pane")
        if isinstance(value, dict):
            if isinstance(value.get("name"), str):
                entry_id = value.get("id")
                return "pane", entry_id if isinstance(entry_id, str) else make_id(value["name"], "pane")
            if isinstance(value.get("template"), str) and isinstance(value.get("names"), list):
                return "group", value["template"]
    return identity(field, value)


def serialize_layout(config, updated_raw):
    """Patch the selected layout's source and validate the complete candidate before return."""
    source = patch(config._document, updated_raw, array_identity=layout_identity)
    load_layout(config.path, config._catalog_override, root=config.catalog.root,
                environ=config.catalog.environ, defaults=config._defaults_document or config._defaults, source=source,
                allow_missing_workspaces=False)
    return source


def rebuild_layout(config, updated_raw, *, path=None, allow_missing_workspaces=False):
    """Validate runtime edits using the catalog and defaults loaded at startup."""
    variables = config.raw.keys() - LAYOUT_FIELDS
    if any(updated_raw.get(key) != config.raw.get(key) for key in LAYOUT_SELECTORS):
        raise ValueError('The template catalog cannot be changed by a runtime edit')
    if updated_raw.keys() - LAYOUT_FIELDS != variables or any(updated_raw[key] != config.raw[key] for key in variables):
        raise ValueError('Layout variables cannot be changed by a runtime edit')
    source = patch(config._document, updated_raw, array_identity=layout_identity)
    return load_layout(path or config.path, config._catalog_override, root=config.catalog.root,
                       environ=config.catalog.environ, defaults=config._defaults_document or config._defaults, source=source,
                       allow_missing_workspaces=allow_missing_workspaces,
                       catalog_snapshot=config.catalog if path is None else None, retained_variables=variables)


class Bindings:
    def __init__(self, root, environ, variables):
        self.root, self.environ, self.variables = root, environ, variables
        self.values = {}

    def lookup(self, key, location, name=None, *, job_title=None, pane_location=None, stack=()):
        if key == "name" and name is not None:
            return name
        if key == "job_title" and job_title is not None:
            return job_title
        if key not in {"APP", "name"} and key in self.variables:
            if key in stack:
                raise location.error(f"circular variable reference: {' → '.join((*stack, key))}")
            if key not in self.values:
                variable = self.variables[key]
                variable.text()
                self.values[key] = resolve_field(
                    variable, lambda dependency, field: self.lookup(dependency, field, stack=(*stack, key)),
                ).value
            return self.values[key]
        if key == "job_title" and name is not None:
            env_key = key.upper() if os.name == "nt" else key
            if env_key not in self.environ:
                if name is DEFER_PANE_VALUE:
                    return DEFER_PANE_VALUE
                if pane_location is not None:
                    origin = location.error("")
                    pane_name = "expanded environment value" if isinstance(name, EnvironmentText) else repr(name)
                    raise pane_location.error(f"no binding for ${{job_title}} in this pane ({pane_name}); referenced at "
                                              f"{origin.path}:{origin.line}:{origin.column}")
        return external_variable(key, self.root, self.environ, location.error)

    def resolve(self, location, name=None, *, job_title=None, pane_location=None):
        return resolve_field(location, lambda key, field: self.lookup(
            key, field, name, job_title=job_title, pane_location=pane_location,
        ))


def select_catalog_entries(section, selection, stock, local, bindings):
    recipe_section = section in {"pane_templates", "template_types"}
    if recipe_section and isinstance(selection.value, dict):
        names = selection.members().items()
        with_overrides = True
    else:
        if recipe_section and not isinstance(selection.value, list):
            raise selection.error("expected an array or an object")
        names = ((bindings.resolve(item).text(allow_empty=True), item) for item in selection.elements())
        with_overrides = False

    selected = {}
    for name, location in names:
        if name in selected:
            raise location.error(f"duplicate name {name!r} in extends.{section}")
        if name not in stock:
            raise location.error(f"extends.{section}: {name!r} is not defined in config/default.template.jsonc")
        entry = stock[name]
        if with_overrides:
            if name in local:
                raise location.error(f"{name!r} is both overridden in extends and defined locally")
            overrides = location.members()
            if "template_type" in overrides:
                raise overrides["template_type"].error("template_type cannot be overridden in extends")
            check_keys(overrides, RECIPE_FIELDS)
            entry = ExtendedRecipe(entry.document, entry.node, overrides, trail=entry.trail)
        selected[name] = local.get(name, entry)
    return selected


def resolve_catalog_extends(extends, stock_document, variables, types, recipes, services, root, environ):
    """Import selected stock entries and the types and variables they depend on."""
    selections = extends.members()
    for section, location in selections.items():
        if section not in CATALOG_SECTIONS:
            raise location.error(f"unknown extends section {section!r}")
    stock_fields = Field(stock_document, stock_document.root).members()
    stock = {section: section_members(stock_fields, section) for section in CATALOG_SECTIONS}
    local = dict(zip(CATALOG_SECTIONS, (variables, types, recipes, services)))
    selectors = Bindings(root, environ, variables)
    selected = {section: select_catalog_entries(section, item, stock[section], local[section], selectors)
                for section, item in selections.items()}
    variables = selected.get("variables", {}) | variables
    types = selected.get("template_types", {}) | types

    # Walk selected entries and their dependencies without exposing additional pane templates.
    pending_recipes = [*selected.get("pane_templates", {}).values(), *recipes.values()]
    pending_types = list(selected.get("template_types", {}))
    pending_variables = list(selected.get("variables", {}))
    inherited_bindings = Bindings(root, environ, stock["variables"] | variables)
    for service in selected.get("services", {}).values():
        pending_variables.extend(variable_references(service))

    visited_types = set()
    while pending_recipes or pending_types:
        if pending_recipes:
            recipe = pending_recipes.pop()
        else:
            name = pending_types.pop()
            if name in visited_types:
                continue
            visited_types.add(name)
            if name not in types:
                if name not in stock["template_types"]:
                    continue  # The existing recipe validator reports the unresolved reference.
                types[name] = stock["template_types"][name]
            recipe = types[name]
        for key, location in recipe.members().items():
            if key == "template_type":
                pending_types.append(inherited_bindings.resolve(location).text())
            if key != "startupCommand":
                pending_variables.extend(variable_references(location))

    visited_variables = {"APP", "name"}
    while pending_variables:
        name = pending_variables.pop()
        if name in visited_variables:
            continue
        visited_variables.add(name)
        if name not in variables:
            if name not in stock["variables"]:
                continue
            variables[name] = stock["variables"][name]
        pending_variables.extend(variable_references(variables[name]))

    return variables, types, recipes | selected.get("pane_templates", {}), selected.get("services", {}) | services


class Catalog:
    def __init__(self, path, root, environ, *, defaults_document=None, stock_document=None):
        # Preserve direct construction for callers that predate the factory.
        loaded = self.load(path, root, environ, defaults_document=defaults_document, stock_document=stock_document)
        self.__dict__.update(loaded.__dict__)

    @classmethod
    def load(cls, path, root, environ, *, defaults_document=None, stock_document=None):
        """Load and validate a catalog and prepare its pane previews."""
        catalog = cls.__new__(cls)
        document = defaults_document if defaults_document is not None else Document(path)
        catalog.path, catalog.source, catalog.root, catalog.environ = document.path, document.source, root, environ
        catalog.location = Field(document, document.root)
        fields = catalog.location.members()
        allowed = set(CATALOG_SECTIONS)
        extends = fields.get("extends")
        if defaults_document is not None:
            allowed.update(("settings", "min_port", "max_port"))
        else:
            allowed.add("extends")
        check_keys(fields, allowed)
        catalog.variables = section_members(fields, "variables")
        catalog.types = section_members(fields, "template_types")
        recipes_location = fields.get("pane_templates")
        if recipes_location is None and defaults_document is None and extends is None:
            raise catalog.location.error("missing required field 'pane_templates'")
        recipes = section_members(fields, "pane_templates")
        if extends is not None:
            services = section_members(fields, "services")
            catalog.variables, catalog.types, recipes, services = resolve_catalog_extends(
                extends, stock_document or load_defaults_document(root),
                catalog.variables, catalog.types, recipes, services, root, environ,
            )
        catalog.bindings = Bindings(root, environ, catalog.variables)
        for name, location in catalog.variables.items():
            if name in {"APP", "name"} or not IDENTIFIER.fullmatch(name):
                raise location.error(f"invalid or reserved variable name {name!r}")
            catalog.bindings.lookup(name, location)
        if extends is None:
            services = section_members(fields, "services")
        catalog._services = catalog.resolve_services(services)
        catalog._types = {name: catalog.inherit(location, (name,)) for name, location in catalog.types.items()}
        catalog._recipes = {name: catalog.inherit(location, ()) for name, location in recipes.items()}
        previews = {}
        for name, recipe in catalog._recipes.items():
            require(recipe, "executable", recipes[name])
            previews[name] = catalog.preview_recipe(recipe)
        for recipe in catalog._types.values():
            catalog.preview_recipe(recipe)
        catalog.templates = {
            name: {key: location.value for key, location in recipe.items()}
            for name, recipe in catalog._recipes.items()
        }
        catalog.metadata = catalog.build_metadata(previews)
        return catalog

    def build_metadata(self, previews):
        metadata = []
        for name, fields in previews.items():
            recipe = cast(Recipe, {key: location.value for key, location in fields.items()})
            metadata.append({
                "id": name,
                "label": recipe.get("label", name),
                "icon": recipe.get("icon"),
                **({"badge": recipe["badge"]} if "badge" in recipe else {}),
                "kind": recipe.get("kind", "shell" if recipe.get("role") == "shell" else "pane"),
                "autoStart": recipe.get("autoStart", True),
                "usesPaneName": any(
                    "name" in variable_references(location)
                    for key, location in self._recipes[name].items()
                    if key != "startupCommand"
                ),
                "configurable": recipe.get("configurable", False),
                "other": recipe.get("other", False),
            })
        return metadata

    def preview_recipe(self, recipe):
        # Validate pane-local values once a pane selects its title. The picker can
        # still show the legacy global values in preview fields.
        fields = self.resolved_recipe(recipe, DEFER_PANE_VALUE, job_title=DEFER_PANE_VALUE)
        for key in recipe.keys() & {"label", "icon", "badge", "kind", "role"}:
            fields[key] = self.bindings.resolve(recipe[key], DEFER_PANE_VALUE)
        return fields

    def resolved_recipe(self, recipe, name, job_title=None, *, pane_location=None,
                        overrides=None, override_bindings=None):
        overrides = overrides or {}
        fields = {}
        for key, location in (recipe | overrides).items():
            bindings = override_bindings if override_bindings is not None and key in overrides else self.bindings
            # Shell source is interpreted only by the selected shell.
            fields[key] = location if key == "startupCommand" else bindings.resolve(
                location, name, job_title=job_title, pane_location=pane_location,
            )
        self.check_recipe(fields)
        return fields

    def inherit(self, location, stack):
        """Flatten template inheritance, with child fields overriding the parent."""
        fields = location.members()
        parent = fields.pop("template_type", None)
        if parent is None:
            return fields
        parent = self.bindings.resolve(parent)
        name = parent.text()
        if name not in self.types:
            raise parent.error(f"unknown template type {parent.describe(repr(name))}")
        if name in stack:
            raise parent.error(f"circular template type: {' → '.join((*stack, name))}")
        return self.inherit(self.types[name], (*stack, name)) | fields

    def resolve_services(self, entries):
        services = {}
        for name, service in entries.items():
            if not ID.fullmatch(name):
                raise service.error(f"invalid service name {name!r}")
            fields = self.bindings.resolve(service).members()
            check_keys(fields, {"check", "timeoutSeconds", "intervalSeconds"})
            check_location = require(fields, "check", service)
            check = check_location.members()
            check_keys(check, {"type", "url", "expect"})
            check_type = require(check, "type", check_location)
            if check_type.value != "httpJson":
                raise check_type.error("service check type must be 'httpJson'")
            url_location = require(check, "url", check_location)
            url = url_location.text()
            validate_service_url(url, url_location)
            expect = require(check, "expect", check_location)
            if not expect.members():
                raise expect.error("service check expect must contain at least one JSON property")
            try:
                json.dumps(expect.value, allow_nan=False)
            except ValueError as error:
                raise expect.error("service check expect must contain only finite JSON numbers") from error
            timings = {}
            for key in ("timeoutSeconds", "intervalSeconds"):
                timing = require(fields, key, service)
                if type(timing.value) not in (float, int) or not 0 < timing.value <= float_info.max:
                    raise timing.error(f"{key} must be a finite positive number of seconds")
                timings[key] = timing.value
            services[name] = {
                "name": name,
                "check": {"type": check_type.value, "url": url, "expect": expect.value},
                **timings,
            }
        return services

    def check_recipe(self, fields):
        check_keys(fields, RECIPE_FIELDS)
        for key, location in fields.items():
            if key in BOOLEANS and type(location.value) is not bool:
                raise location.error(f"{key} must be a boolean")
            if key == "kind" and not location.deferred and location.value not in ("shell", "pane"):
                raise location.error("kind must be 'shell' or 'pane'")
            if key == "readyTimeout" and (type(location.value) is not int or location.value < 1):
                raise location.error("readyTimeout must be a positive number of seconds")
            if key in TEXT:
                command = key == "startupCommand"
                location.text(allow_empty=command, multiline=command)
            elif key in {"args", "pathPrepend", "readyAfter", "requires"}:
                entries = [location] if key == "readyAfter" and isinstance(location.value, str) else location.elements()
                for entry in entries:
                    entry.text(allow_empty=key == "args", multiline=key == "args")
            elif key == "requiresServices":
                for entry in location.elements():
                    name = entry.text()
                    if not entry.deferred and name not in self._services:
                        raise entry.error(f"unknown service {entry.describe(repr(name))}")
            elif key == "env":
                for name, entry in location.members().items():
                    if not name or "=" in name or "\0" in name:
                        raise entry.error("invalid environment variable name")
                    entry.text(allow_empty=True, multiline=True)
            elif key == "executable":
                self.executable_candidates(location)
            elif key == "instructions":
                instruction = location.members()
                check_keys(instruction, {"master", "destination"})
                master = require(instruction, "master", location)
                stem, suffix = ntpath.splitext(master.text())
                if not master.deferred and (suffix != ".md" or not valid_role_stem(stem)):
                    raise master.error("instruction master must be a role Markdown basename beside the catalog")
                destination = require(instruction, "destination", location)
                if destination.text() not in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"} and not destination.deferred:
                    raise destination.error("instruction destination must be AGENTS.md, CLAUDE.md or GEMINI.md")
            elif key == "badge":
                badge = location.members()
                check_keys(badge, {"colors", "fillPath", "strokePath", "iconFile"})
                colors = require(badge, "colors", location).elements()
                if not 1 <= len(colors) <= 2:
                    raise location.error("badge colors must contain one or two six-digit hex colors")
                for color in colors:
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color.text()) and not color.deferred:
                        raise color.error("badge colors must contain one or two six-digit hex colors")
                inline_paths = badge.keys() & {"fillPath", "strokePath"}
                if "iconFile" in badge:
                    icon = badge["iconFile"]
                    if inline_paths:
                        raise icon.error("badge iconFile cannot be combined with fillPath or strokePath")
                    self.check_badge_icon_file(icon)
                elif not inline_paths:
                    raise location.error("badge requires an iconFile, fillPath, or strokePath")
                for path in inline_paths:
                    badge[path].text()

    def check_badge_icon_file(self, location):
        value = location.text()
        if location.deferred:
            return
        if not BADGE_ICON_FILE.fullmatch(value):
            raise location.error("badge iconFile must use assets/badges/<name>.svg")
        try:
            static = static_root(self.root, self.environ).resolve()
            resolved = (static / value).resolve()
        except (OSError, RuntimeError) as error:
            raise location.error("could not resolve badge iconFile") from error
        if not resolved.is_relative_to(static / "assets" / "badges"):
            raise location.error("badge iconFile resolves outside static/assets/badges")

    def executable_candidates(self, location):
        value = location.value
        if isinstance(value, str):
            return [location.text()]
        fields = location.members()
        check_keys(fields, {"findOnPath"})
        candidates = require(fields, "findOnPath", location).elements()
        if not candidates:
            raise location.error("findOnPath needs at least one executable")
        return [item.text() for item in candidates]

    def instruction_fields(self, pane):
        recipe = self._recipes[pane["template"]]
        if "instructions" not in recipe:
            return None
        return self.bindings.resolve(recipe["instructions"], pane["title"], job_title=pane.get("job_title")).members()

    def resolve(self, template, name, *, overrides=None, pane_id=None):
        """Resolve a catalog recipe for Add Pane. No process is launched."""
        location = self.location
        synthetic = Document(self.path, json.dumps({} if overrides is None else overrides, ensure_ascii=False))
        fields = Field(synthetic, synthetic.root).members()
        title = pane_job_title(fields.pop("job_title", None))
        return self._resolve(template, name, fields, pane_id, location, job_title=title)

    def _resolve(self, template, name, overrides, pane_id, location, workspace_setup=None, *,
                 job_title=None, override_bindings=None):
        if not isinstance(template, str) or template not in self._recipes:
            raise location.error(f"unknown pane template {location.describe(repr(template))} in catalog. "
                                 "Check the template name or select a catalog with 'template_file'.")
        if (not isinstance(name, str) or not name.strip() or any(ord(char) < 32 for char in name)):
            raise location.error("pane name must be nonempty text without control characters")
        pane_id = make_id(name, "pane") if pane_id is None else pane_id
        if not isinstance(pane_id, str) or not ID.fullmatch(pane_id):
            raise location.error("invalid pane ID")
        for key in ("paneWorkspace", "instructions"):
            if key in overrides:
                raise overrides[key].error(f"{key} can only be set in a catalog recipe")
        recipe = self.resolved_recipe(self._recipes[template], name,
                                      job_title.value if job_title is not None else None, pane_location=location,
                                      overrides=overrides, override_bindings=override_bindings)

        def value(key, default):
            item = recipe.get(key)
            if item is None:
                return default
            return item.value

        def items(key):
            item = recipe.get(key)
            if item is None:
                return []
            entries = [item] if isinstance(item.value, str) else item.elements()
            return [entry.value for entry in entries]

        base = self.path.parent
        cwd_location = recipe.get("cwd", location)
        raw_cwd = value("cwd", str(self.root.parent))
        if value("paneWorkspace", False):
            paths = pane_workspace_paths(self.root, name, Path(os.path.abspath(base / raw_cwd)), cwd_location)
            temp_root, cwd, _, _ = paths
            for path in paths:
                if not check_workspace_directory(path, cwd_location) and workspace_setup is None:
                    missing = cwd if path == temp_root else path
                    raise cwd_location.error(f"working directory does not exist: {missing}")
            if workspace_setup is not None:
                workspace_setup.append((paths, cwd_location))
        else:
            cwd = resolve_path(raw_cwd, base)
            if not cwd.is_dir():
                raise cwd_location.error(f"working directory does not exist: {cwd_location.describe(cwd)}")
        if "requires" in recipe:
            for item in recipe["requires"].elements():
                required_path = resolve_path(item.value, base)
                if not required_path.exists():
                    raise item.error(f"required path does not exist: {item.describe(required_path)}")
        path_prepend = [str(resolve_path(entry, base)) for entry in items("pathPrepend")]
        env_fields = recipe["env"].members() if "env" in recipe else {}
        env = {key: item.value for key, item in env_fields.items()}
        env_path = next((value for key, value in env.items() if key.upper() == "PATH"), self.environ.get("PATH", ""))
        search = os.pathsep.join([*path_prepend, *env_path.split(os.pathsep)])
        executable_field = recipe["executable"]
        candidates = self.executable_candidates(executable_field)
        executable = None
        for candidate in candidates:
            if Path(candidate).is_absolute() or "/" in candidate or "\\" in candidate:
                path = resolve_path(candidate, base)
                if path.is_file():
                    executable = str(path)
                    break
            elif match := shutil.which(candidate, path=search):
                executable = str(Path(match).resolve())
                break
        if executable is None:
            locations = ([executable_field] if isinstance(executable_field.value, str)
                         else executable_field.at("findOnPath").elements())
            raise executable_field.error("executable not found: " + ", ".join(
                item.describe(candidate) for item, candidate in zip(locations, candidates, strict=True)))
        kind = value("kind", "shell" if value("role", "custom") == "shell" else "pane")
        pane: PaneDefinition = {"id": pane_id, "title": name, "template": template, "kind": kind,
                "role": value("role", "shell" if kind == "shell" else "custom"),
                "command": [executable, *items("args")], "cwd": str(cwd), "autoStart": value("autoStart", True),
                "ptyBridge": value("ptyBridge", False), "env": env, "pathPrepend": path_prepend}
        if job_title is not None:
            pane["job_title"] = job_title.value
        for key in (
            "shellType", "startupCommand", "configuredShell", "configurable", "elevated", "other", "readyTimeout", "label",
        ):
            if key in recipe:
                pane[key] = value(key, None)
        if "readyAfter" in recipe:
            pane["readyAfter"] = items("readyAfter")
        if "requiresServices" in recipe:
            names = dict.fromkeys(entry.value for entry in recipe["requiresServices"].elements())
            if names:
                pane["requiresServices"] = [self._services[name] for name in names]
        return pane


class Recipe(TypedDict, total=False):
    executable: str | dict[str, list[str]]
    args: list[str]
    cwd: str
    role: str
    kind: str
    label: str
    icon: str
    shellType: str
    startupCommand: str
    autoStart: bool
    ptyBridge: bool
    elevated: bool
    other: bool
    configuredShell: bool
    configurable: bool
    paneWorkspace: bool
    pathPrepend: list[str]
    env: dict[str, str]
    readyAfter: str | list[str]
    readyTimeout: int
    requires: list[str]
    requiresServices: list[str]
    badge: dict[str, str | list[str]]
    instructions: dict[str, str]


class PaneDefinition(TypedDict):
    id: str
    title: str
    template: str
    kind: str
    role: str
    command: list[str]
    cwd: str
    autoStart: bool
    ptyBridge: bool
    env: dict[str, str]
    pathPrepend: list[str]
    job_title: NotRequired[str]
    shellType: NotRequired[str]
    startupCommand: NotRequired[str]
    configuredShell: NotRequired[bool]
    configurable: NotRequired[bool]
    elevated: NotRequired[bool]
    other: NotRequired[bool]
    readyTimeout: NotRequired[int]
    label: NotRequired[str]
    readyAfter: NotRequired[list[str]]
    requiresServices: NotRequired[list[dict[str, object]]]


class Workspace(TypedDict):
    id: str
    name: str
    layout: dict[str, dict[str, int]]
    maximized: str | None
    layoutStyle: NotRequired[str]
    minColumnWidthPx: NotRequired[int]
    minRowHeightPx: NotRequired[int]


@dataclass(frozen=True, kw_only=True)
class LayoutConfig:
    path: Path
    source: str = field(repr=False)
    raw: dict = field(repr=False)
    profile: str
    port: int | None
    data_dir: Path
    keep_running_without_browser: bool
    startup_cmd: tuple[str, ...]
    dchatroom_rules_file: Path | None
    panes: list[PaneDefinition]
    workspaces: list[Workspace]
    settings: dict
    settings_defaults: dict
    catalog: Catalog
    _document: Document = field(repr=False)
    _defaults: dict = field(repr=False)
    _defaults_document: Document | None = field(repr=False)
    _catalog_override: Path | None = field(repr=False)
    catalog_selector: str | None = field(repr=False)
    pane_sources: dict = field(repr=False)
    instruction_sources: dict[str, Field] = field(repr=False)


def pane_entries(location, bindings):
    if isinstance(location.value, str):
        location = bindings.resolve(location)
        name = location.text()
        return name, [location], None, {}, location, None
    fields = location.members()
    check_keys(fields, RECIPE_FIELDS | {"id", "name", "names", "template", "job_title"})
    template = bindings.resolve(require(fields, "template", location))
    entry_id = fields.pop("id", None)
    single, group = fields.pop("name", None), fields.pop("names", None)
    if (single is None) == (group is None) or (group is not None and entry_id is not None):
        raise location.error("use one pane name or a group of names; only single panes may declare an ID")
    names = [single] if single is not None else group.elements()
    if not names:
        raise group.error("names needs at least one pane name")
    fields.pop("template")
    job_title = pane_job_title(fields.pop("job_title", None))
    return (template.text(), [bindings.resolve(member) for member in names],
            validate_id(bindings.resolve(entry_id)) if entry_id else None, fields, template, job_title)


def workspace_geometry(fields, pane_ids):
    if "layout" not in fields:
        return auto_tile(pane_ids)
    layout = fields["layout"].members()
    if set(layout) != set(pane_ids):
        raise fields["layout"].error("layout must contain one rectangle for each pane ID")
    rectangles = {}
    for key, location in layout.items():
        rectangle = location.value
        if (not isinstance(rectangle, dict) or set(rectangle) != {"x", "y", "w", "h"}
                or any(type(value) is not int for value in rectangle.values())):
            raise location.error(f"pane {key!r} needs integer x, y, w and h coordinates")
        x, y, w, h = (rectangle[k] for k in ("x", "y", "w", "h"))
        if min(x, y) < 0 or min(w, h) < 1 or x + w > 12:
            raise location.error(f"pane {key!r} is outside the workspace grid")
        rectangles[key] = rectangle
    return rectangles


WORKSPACE_LAYOUT_OPTIONS = ("layoutStyle", "minColumnWidthPx", "minRowHeightPx")


def workspace_layout_option_error(key, value):
    if key == "layoutStyle":
        if value not in ("auto-retile", "columns", "rows"):
            return "layoutStyle must be auto-retile, columns or rows"
    elif type(value) is not int or not 1 <= value <= 2**53 - 1:
        return f"{key} must be a positive whole-pixel value within the safe integer range"
    return None


def resolve_workspaces(location, catalog, bindings, workspace_setup=None):
    panes: list[PaneDefinition] = []
    workspaces: list[Workspace] = []
    pane_names, pane_ids, space_names, space_ids = set(), set(), set(), set()
    locations = {}
    sources = {}
    instruction_sources = {}
    for workspace in location.elements():
        fields = workspace.members()
        check_keys(fields, {"id", "workspace", "panes", "layout", "maximized", *WORKSPACE_LAYOUT_OPTIONS})
        options = {}
        for key in WORKSPACE_LAYOUT_OPTIONS:
            if key in fields:
                option = bindings.resolve(fields[key])
                value = option.value
                if error := workspace_layout_option_error(key, value):
                    raise option.document.error(error, option.node.start)
                options[key] = value
        title = bindings.resolve(require(fields, "workspace", workspace))
        name = title.text()
        space_id = validate_id(bindings.resolve(fields["id"])) if "id" in fields else make_id(name, "workspace")
        if name.casefold() in space_names or space_id.casefold() in space_ids:
            raise title.error(f"duplicate workspace name or ID: {title.describe(repr(name))}")
        space_names.add(name.casefold())
        space_ids.add(space_id.casefold())
        ordered = []
        for entry in require(fields, "panes", workspace).elements():
            template, names, explicit_id, overrides, reference, job_title = pane_entries(entry, bindings)
            for index, member in enumerate(names):
                title = member.text()
                pane_id = explicit_id or make_id(title, "pane")
                if title.casefold() in pane_names or pane_id.casefold() in pane_ids:
                    raise member.error(f"duplicate pane name or ID: {member.describe(repr(title))}")
                if len(panes) >= 32:
                    raise member.error("a layout can contain at most 32 panes")
                pane = catalog._resolve(template, title, overrides, pane_id, reference, workspace_setup,
                                        job_title=job_title, override_bindings=bindings)
                instruction_sources[pane_id] = job_title or reference
                pane_names.add(title.casefold())
                pane_ids.add(pane_id.casefold())
                locations[pane_id] = overrides.get("readyAfter", catalog._recipes[template].get("readyAfter", entry))
                sources[pane_id] = (entry.value, index)
                ordered.append(pane_id)
                panes.append(pane)
        if "layout" in fields:
            fields["layout"] = bindings.resolve(fields["layout"])
        layout = workspace_geometry(fields, ordered)
        maximized = bindings.resolve(fields["maximized"]).value if "maximized" in fields else None
        if maximized is not None and maximized not in ordered:
            raise fields["maximized"].error("maximized must reference a pane ID in this workspace")
        workspaces.append({"id": space_id, "name": name, "layout": layout, "maximized": maximized, **options})
    if not workspaces:
        raise location.error("a layout needs at least one workspace")

    pane_by_id = {pane["id"]: pane for pane in panes}
    pane_by_name = {pane["title"]: pane["id"] for pane in panes}
    for pane in panes:
        if "readyAfter" not in pane:
            continue
        dependencies = [target if target in pane_by_id else pane_by_name.get(target) for target in pane["readyAfter"]]
        if any(target is None for target in dependencies):
            raise locations[pane["id"]].error("readyAfter references an unknown pane")
        pane["readyAfter"] = list(dict.fromkeys(dependencies))

    def visit(pane_id, active, done):
        if pane_id in active:
            raise locations[pane_id].error("circular readyAfter dependency")
        if pane_id not in done:
            for dependency in pane_by_id[pane_id].get("readyAfter", []):
                visit(dependency, active | {pane_id}, done)
            done.add(pane_id)

    done = set()
    for pane_id in pane_by_id:
        visit(pane_id, set(), done)
    return panes, workspaces, sources, instruction_sources


def layout_profile(path, fields, location):
    profile = fields["profile"].text() if "profile" in fields else path.stem
    if not ID.fullmatch(profile):
        raise fields.get("profile", location).error("profile must be a simple name for its data directory")
    return profile


def load_layout_identity(path):
    """Read the selected layout and profile for instance lookup without loading recipes."""
    path = Path(path).resolve()
    document = Document(path)
    location = Field(document, document.root)
    fields = location.members()
    profile = fields.get("profile")
    if profile is not None and isinstance(profile.value, str) and "${" in profile.value:
        root = app_root()
        environ = environment()
        fields, variables = layout_fields(location)
        bindings = Bindings(root, environ, variables)
        selector = catalog_selector(fields, bindings)
        catalog = load_selected_catalog(selector, location, None, root, environ, None)
        fields["profile"] = bind_layout(catalog, bindings).resolve(profile)
    return path, layout_profile(path, fields, location)


def literal_layout_field(trail):
    match trail:
        case ("workspaces", _, "panes", _, "startupCommand" | "job_title"):
            return True
        case _:
            return False


def layout_fields(location, retained_variables=()):
    fields, declarations = {}, {}
    for key, item in location.members().items():
        if key in LAYOUT_FIELDS:
            fields[key] = item
        else:
            declarations[key] = item
    pending = [key for item in fields.values() for key in variable_references(item, skip=literal_layout_field)]
    pending.extend(retained_variables)
    variables = {}
    while pending:
        key = pending.pop()
        if key not in declarations or key in variables:
            continue
        item = declarations[key]
        if key in RESERVED_LAYOUT_VARIABLES or not IDENTIFIER.fullmatch(key):
            raise item.error(f"invalid or reserved layout variable name {key!r}")
        item.text()
        variables[key] = item
        pending.extend(variable_references(item))
    check_keys(declarations, variables)
    return fields, variables


def catalog_selector(fields, bindings):
    if "template_file" in fields and "config_file" in fields:
        raise fields["config_file"].error("config_file and template_file cannot both be set")
    selector = fields.get("config_file", fields.get("template_file"))
    return bindings.resolve(selector) if selector is not None else None


def bind_layout(catalog, selector_bindings):
    for name, location in selector_bindings.variables.items():
        if name in catalog.variables:
            raise location.error(f"layout variable {name!r} also exists in the selected catalog")
    bindings = Bindings(catalog.root, catalog.environ, catalog.variables | selector_bindings.variables)
    # Catalog values were resolved in catalog scope. Keep values already used to select it as well.
    bindings.values.update(catalog.bindings.values)
    bindings.values.update(selector_bindings.values)
    return bindings


def load_selected_catalog(selector, location, override, root, environ, defaults_document):
    if selector is None and override is None:
        document = defaults_document or load_defaults_document(root)
        return Catalog.load(document.path, root, environ, defaults_document=document)
    field_name = f"{selector.trail[-1]!r} field" if selector is not None else "catalog override"
    try:
        path = override or layout_catalog_path(root, location.document.path, selector.text())
    except (OSError, RuntimeError, ValueError):
        if selector is not None and isinstance(selector.node, ExpandedString):
            raise selector.error(f"cannot resolve expanded {selector.trail[-1]}") from None
        raise
    if path == shared_defaults_path(root):
        document = defaults_document or load_defaults_document(root)
        return Catalog.load(document.path, root, environ, defaults_document=document)
    try:
        return Catalog.load(path, root, environ, stock_document=defaults_document)
    except LayoutConfigError as exc:
        if isinstance(exc.__cause__, (OSError, UnicodeError)):
            if selector is not None and isinstance(selector.node, ExpandedString):
                raise selector.error(f"cannot read template catalog from expanded {field_name}") from None
            raise (selector or location).error(f"cannot read template catalog {path} from {field_name}:\n"
                                               f"{exc.message}") from exc
        if selector is None:
            raise
        origin = selector.error("")
        raise LayoutConfigError(exc.path, exc.line, exc.column, f"{exc.message}\n"
                                f"selected by {field_name} at {origin.path}:{origin.line}:{origin.column}") from exc


def profile_relative_path(location, profile_path):
    if location is None:
        return None
    path = Path(location.text())
    if path.anchor and not path.is_absolute():
        raise location.error("expected an absolute path or a path relative to the profile")
    return profile_path.parent / path


def layout_bindings(location, root, environ, defaults, catalog_path, catalog_snapshot, retained_variables):
    fields, variables = layout_fields(location, retained_variables)
    selector_bindings = Bindings(root, environ, variables)
    selector = catalog_selector(fields, selector_bindings)
    override = resolve_catalog_path(root, Path(catalog_path)) if catalog_path is not None else None
    defaults_document = load_defaults_document(root) if defaults is None else defaults if isinstance(defaults, Document) else None
    if defaults_document is not None:
        defaults = defaults_document.root.value
    catalog = catalog_snapshot
    if catalog is None:
        catalog = load_selected_catalog(selector, location, override, root, environ, defaults_document)
    bindings = bind_layout(catalog, selector_bindings)
    return fields, bindings, catalog, selector, override, defaults, defaults_document


def lookup_dchatroom_rules_file(path, root):
    """Resolve just the selected layout's import path without preparing its panes."""
    path = Path(path).resolve()
    document = Document(path)
    location = Field(document, document.root)
    rules_file = location.members().get("dchatroom_rules_file")
    if rules_file is not None and "${" in rules_file.text():
        _, bindings, *_ = layout_bindings(location, root, environment(), None, None, None, ())
        rules_file = bindings.resolve(rules_file)
    return profile_relative_path(rules_file, path)


def load_layout(layout_path, catalog_path=None, *, root=None, environ=None, defaults=None, source=None,
                prepare_workspaces=False, allow_missing_workspaces=None, catalog_snapshot=None, retained_variables=()):
    """Read and validate a layout and any catalog selected relative to it."""
    root = Path(root).resolve() if root is not None else app_root()
    path = Path(layout_path).resolve()
    document = Document(path, source)
    location = Field(document, document.root)
    fields, bindings, catalog, selector, override, defaults, defaults_document = layout_bindings(
        location, root, environment(environ), defaults, catalog_path, catalog_snapshot, retained_variables,
    )
    if not isinstance(defaults, dict):
        raise location.error("expected configuration defaults to be an object")
    fields = {key: bindings.resolve(item) if key not in LAYOUT_SELECTORS | {"workspaces"} else item
              for key, item in fields.items()}
    profile = layout_profile(path, fields, location)
    port_error = "port must be an integer between 1 and 65535"
    port = optional(fields, "port", int, None, error=port_error)
    if port is not None and not 1 <= port <= 65535:
        raise fields["port"].error(port_error)
    try:
        data_dir = profile_data_dir(root, profile)
    except ValueError as exc:
        raise fields.get("profile", location).error(str(exc)) from exc
    keep_running = optional(
        fields, "keep_running_without_browser", bool, False, error="keep_running_without_browser must be a boolean",
    )
    startup_cmd = ()
    if "startup_cmd" in fields:
        command = fields["startup_cmd"]
        argv = command.elements()
        if not argv:
            raise command.error("startup_cmd must contain an executable")
        startup_cmd = tuple(arg.text(allow_empty=index > 0) for index, arg in enumerate(argv))
    rules_file = profile_relative_path(fields.get("dchatroom_rules_file"), path)
    if allow_missing_workspaces is None:
        allow_missing_workspaces = bool(startup_cmd)
    workspace_setup = [] if prepare_workspaces or allow_missing_workspaces else None
    panes, workspaces, pane_sources, instruction_sources = resolve_workspaces(
        require(fields, "workspaces", location), catalog, bindings, workspace_setup,
    )
    active_error = "activeWorkspace must reference a workspace ID"
    active = optional(fields, "activeWorkspace", str, workspaces[0]["id"], error=active_error)
    if not any(active == workspace["id"] for workspace in workspaces):
        raise fields.get("activeWorkspace", location).error(active_error)
    raw_settings = fields["settings"].members() if "settings" in fields else {}
    for reserved in {"version", "workspaces", "activeWorkspaceId"} & raw_settings.keys():
        raise raw_settings[reserved].error(f"settings cannot override derived field {reserved!r}")
    default_settings = defaults.get("settings", {})
    if default_settings:
        stock = defaults_document or Document(path, json.dumps({"settings": default_settings}))
        stock_fields = Field(stock, stock.root).at("settings")
        default_bindings = (Bindings(root, environ, section_members(Field(stock, stock.root).members(), "variables"))
                            if defaults_document is not None else catalog.bindings)
        default_settings = default_bindings.resolve(stock_fields).value
    settings = default_settings | {key: item.value for key, item in raw_settings.items()}
    settings.setdefault("saveLayoutOnEdit", True)
    if type(settings["saveLayoutOnEdit"]) is not bool:
        raise raw_settings.get("saveLayoutOnEdit", location).error("saveLayoutOnEdit must be a boolean")
    settings.update(version=1, workspaces=workspaces, activeWorkspaceId=active)
    if prepare_workspaces:
        for paths, cwd_location in workspace_setup:
            for path in paths:
                check_workspace_directory(path, cwd_location, create=True)
    return LayoutConfig(
        path=path,
        source=document.source,
        raw=document.root.value,
        profile=profile,
        port=port,
        data_dir=data_dir,
        keep_running_without_browser=keep_running,
        startup_cmd=startup_cmd,
        dchatroom_rules_file=rules_file,
        panes=panes,
        workspaces=workspaces,
        settings=settings,
        settings_defaults=default_settings,
        catalog=catalog,
        _document=document,
        _defaults=defaults,
        _defaults_document=defaults_document,
        _catalog_override=override,
        catalog_selector=selector.text() if selector is not None else None,
        pane_sources=pane_sources,
        instruction_sources=instruction_sources,
    )
