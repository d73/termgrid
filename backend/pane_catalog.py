"""Load pane templates and resolve launch recipes, workspaces and service requirements."""

import json
import ntpath
import os
import re
import shutil
from dataclasses import dataclass, replace
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK
from sys import float_info
from typing import NotRequired, TypedDict, cast
from urllib.parse import urlsplit

from backend.config_defaults import load_defaults_document
from backend.config_expansion import (
    DEFER_PANE_VALUE,
    IDENTIFIER,
    EnvironmentText,
)
from backend.config_fields import (
    ID,
    Bindings,
    Field,
    check_keys,
    make_id,
    require,
    scratch_directory,
    section_members,
    variable_references,
)
from backend.jsonc import Document
from backend.paths import (
    static_root,
)

ROLE_STEM = re.compile(r"[A-Za-z][A-Za-z0-9_-]*\Z")
WORKER_TITLE_ALIAS = re.compile(r"Worker[1-8]\Z")
BADGE_ICON_FILE = re.compile(r"assets/badges/[A-Za-z0-9_-]+\.svg")
BOOLEANS = {"autoStart", "ptyBridge", "elevated", "other", "configuredShell", "configurable", "paneWorkspace"}
TEXT = {"cwd", "role", "kind", "label", "icon", "shellType", "startupCommand", "managedAgent"}
RECIPE_FIELDS = BOOLEANS | TEXT | {
    "executable", "args", "pathPrepend", "env", "readyAfter", "readyTimeout", "requires", "requiresServices", "badge",
    "instructions", "workspaceGeneration",
}
CATALOG_SECTIONS = ("variables", "template_types", "pane_templates", "services")


@dataclass(frozen=True)
class ExtendedRecipe(Field):
    overrides: dict

    def members(self):
        return super().members() | self.overrides


def join_arrays(head, tail):
    """Concatenate two array fields; an entry error may point into the other file's text."""
    head.elements()
    tail.elements()
    node = replace(head.node, value=[*head.value, *tail.value],
                   children=[*head.node.children, *tail.node.children])
    return Field(head.document, node, trail=head.trail)


def resolve_path(value, base):
    path = Path(value)
    return (base / path).resolve()


def reserved_windows_name(name):
    is_reserved = getattr(ntpath, "isreserved", None)
    return is_reserved(name) if is_reserved else PureWindowsPath(name).is_reserved()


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


def workspace_name(name, generation, location):
    if generation is None:
        return name
    if not isinstance(generation, str) or not re.fullmatch("[a-f0-9]{24}", generation):
        raise location.error("invalid workspace generation")
    return f"{name}.generation-{generation}"


def pane_workspace_paths(root, name, cwd, location, generation=None):
    if (reserved_windows_name(name) or name in {".", ".."} or name.endswith((" ", "."))
            or any(char in name for char in '<>:"/\\|?*')
            or name.casefold() == "scratch" or ".generation-" in name.casefold() or "\x7f" in name):
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else repr(name)
        raise location.error(f"invalid pane workspace folder name: {shown}")
    temp_root = root.parent / "Temp"
    name = workspace_name(name, generation, location)
    workspace = temp_root / name
    if cwd != workspace:
        shown = "(expanded environment value)" if isinstance(name, EnvironmentText) else workspace
        raise location.error(f"pane workspace must use {shown}")
    scratch_root = temp_root / "Scratch"
    return temp_root, workspace, scratch_root, scratch_directory(root, name)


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
            check_keys(overrides, RECIPE_FIELDS | {"argsAppend"})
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
    local = dict(zip(CATALOG_SECTIONS, (variables, types, recipes, services), strict=True))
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

    visited_variables = {"APP", "name", "scratch"}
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
    @classmethod
    def load(cls, path, root, environ, *, defaults_document=None, stock_document=None, source=None):
        """Load and validate a catalog and prepare its pane previews."""
        document = defaults_document if defaults_document is not None else Document(path, source)
        return cls(document, root, environ, is_default=defaults_document is not None, stock_document=stock_document)

    def __init__(self, document: Document, root: Path, environ: dict[str, str], *, is_default: bool,
                 stock_document: Document | None):
        self.path, self.source, self.root, self.environ = document.path, document.source, root, environ
        self.location = Field(document, document.root)
        fields = self.location.members()
        allowed: set[str] = set(CATALOG_SECTIONS)
        extends = fields.get("extends")
        if is_default:
            allowed.update(("settings", "min_port", "max_port"))
        else:
            allowed.add("extends")
        check_keys(fields, allowed)
        self.variables = section_members(fields, "variables")
        self.types = section_members(fields, "template_types")
        recipes_location = fields.get("pane_templates")
        if recipes_location is None and not is_default and extends is None:
            raise self.location.error("missing required field 'pane_templates'")
        recipes = section_members(fields, "pane_templates")
        services = section_members(fields, "services")
        if extends is not None:
            self.variables, self.types, recipes, services = resolve_catalog_extends(
                extends, stock_document or load_defaults_document(root),
                self.variables, self.types, recipes, services, root, environ,
            )
        self.bindings = Bindings(root, environ, self.variables)
        for name, location in self.variables.items():
            if name in {"APP", "name", "scratch"} or not IDENTIFIER.fullmatch(name):
                raise location.error(f"invalid or reserved variable name {name!r}")
            self.bindings.lookup(name, location)
        self._services = self.resolve_services(services)
        self._types = {name: self.inherit(location, (name,)) for name, location in self.types.items()}
        self._recipes = {name: self.inherit(location, ()) for name, location in recipes.items()}
        previews = {}
        for name, recipe in self._recipes.items():
            require(recipe, "executable", recipes[name])
            previews[name] = self.preview_recipe(recipe)
        for recipe in self._types.values():
            self.preview_recipe(recipe)
        self.templates = {
            name: {key: location.value for key, location in recipe.items()}
            for name, recipe in self._recipes.items()
        }
        self.metadata = self.build_metadata(previews)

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
                    not {"name", "scratch"}.isdisjoint(variable_references(location))
                    for key, location in self._recipes[name].items()
                    if key != "startupCommand"
                ),
                "usesJobTitle": self.uses_job_title(self._recipes[name]),
                "configurable": recipe.get("configurable", False),
                "other": recipe.get("other", False),
            })
        return metadata

    def uses_job_title(self, recipe):
        pending = [reference for key, location in recipe.items() if key != "startupCommand"
                   for reference in variable_references(location)]
        visited = set()
        while pending:
            name = pending.pop()
            if name == "job_title":
                return True
            if name not in visited and name in self.variables:
                visited.add(name)
                pending.extend(variable_references(self.variables[name]))
        return False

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
        folder = name
        if "workspaceGeneration" in recipe:
            generation = recipe["workspaceGeneration"]
            workspace_name("", generation.text(), generation)
            if name is not DEFER_PANE_VALUE:
                folder = workspace_name(name, generation.value, generation)
        for key, location in (recipe | overrides).items():
            bindings = override_bindings if override_bindings is not None and key in overrides else self.bindings
            # Shell source is interpreted only by the selected shell.
            fields[key] = location if key == "startupCommand" else bindings.resolve(
                location, folder if key == "cwd" else name, job_title=job_title, pane_location=pane_location,
                scratch_name=folder,
            )
        self.check_recipe(fields)
        return fields

    def inherit(self, location, stack):
        """Flatten template inheritance, with child fields overriding the parent."""
        fields = location.members()
        parent = fields.pop("template_type", None)
        append = fields.pop("argsAppend", None)
        inherited = {}
        if parent is not None:
            parent = self.bindings.resolve(parent)
            name = parent.text()
            if name not in self.types:
                raise parent.error(f"unknown template type {parent.describe(repr(name))}")
            if name in stack:
                raise parent.error(f"circular template type: {' → '.join((*stack, name))}")
            inherited = self.inherit(self.types[name], (*stack, name))
        fields = inherited | fields
        if append is not None:
            if "args" in location.members():
                raise append.error("argsAppend cannot be combined with args in the same entry")
            if "args" not in inherited:
                raise append.error("argsAppend requires an args array inherited from template_type")
            fields["args"] = join_arrays(inherited["args"], append)
        return fields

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
                seconds = timing.value
                if (type(seconds) is not float and type(seconds) is not int) or not 0 < seconds <= float_info.max:
                    raise timing.error(f"{key} must be a finite positive number of seconds")
                timings[key] = seconds
            services[name] = {
                "name": name,
                "check": {"type": check_type.value, "url": url, "expect": expect.value},
                **timings,
            }
        return services

    def check_recipe(self, fields):
        check_keys(fields, RECIPE_FIELDS)
        for key, location in fields.items():
            if key == "managedAgent" and not location.deferred and location.value not in ("codex", "claude", "agy"):
                raise location.error("managedAgent must be codex, claude or agy")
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
                 job_title=None, override_bindings=None, offline=False):
        if not isinstance(template, str) or template not in self._recipes:
            raise location.error(f"unknown pane template {location.describe(repr(template))} in catalog. "
                                 "Check the template name or select a catalog with 'template_file'.")
        if (not isinstance(name, str) or not name.strip() or any(ord(char) < 32 for char in name)):
            raise location.error("pane name must be nonempty text without control characters")
        pane_id = make_id(name, "pane") if pane_id is None else pane_id
        if not isinstance(pane_id, str) or not ID.fullmatch(pane_id):
            raise location.error("invalid pane ID")
        for key in ("paneWorkspace", "instructions", "workspaceGeneration"):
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
            paths = pane_workspace_paths(self.root, name, Path(os.path.abspath(base / raw_cwd)), cwd_location,
                                         value("workspaceGeneration", None))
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
                if not offline and not required_path.exists():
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
                if offline or path.is_file():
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
        if "managedAgent" in recipe:
            provider = recipe["managedAgent"].value
            if value("elevated", False):
                raise recipe["managedAgent"].error("managedAgent cannot use the elevated shell launch path")
            if provider not in ("codex", "claude", "agy"):
                raise recipe["managedAgent"].error("managedAgent must be codex, claude or agy")
            wrapper = "antigravity" if provider == "agy" else provider
            if (kind != "pane" or not pane["ptyBridge"] or pane["command"][2:3] != [wrapper]
                    or Path(pane["command"][1]).name != "wrapper.py"):
                raise recipe["managedAgent"].error("managedAgent requires the matching aiChat wrapper and ptyBridge")
            client = Path(pane["command"][1]).parent / "aichat" / "wrappers" / "managed.py"
            if not offline and not client.is_file():
                raise recipe["managedAgent"].error("Update aiChat before enabling managed sessions")
            pane["managedAgent"] = provider
        if job_title is not None:
            pane["job_title"] = job_title.value
        if "shellType" in recipe:
            pane["shellType"] = recipe["shellType"].value
        if "startupCommand" in recipe:
            pane["startupCommand"] = recipe["startupCommand"].value
        if "configuredShell" in recipe:
            pane["configuredShell"] = recipe["configuredShell"].value
        if "configurable" in recipe:
            pane["configurable"] = recipe["configurable"].value
        if "elevated" in recipe:
            pane["elevated"] = recipe["elevated"].value
        if "other" in recipe:
            pane["other"] = recipe["other"].value
        if "readyTimeout" in recipe:
            pane["readyTimeout"] = recipe["readyTimeout"].value
        if "label" in recipe:
            pane["label"] = recipe["label"].value
        if "workspaceGeneration" in recipe:
            pane["workspaceGeneration"] = recipe["workspaceGeneration"].value
        if "readyAfter" in recipe:
            pane["readyAfter"] = items("readyAfter")
        if "requiresServices" in recipe:
            names = dict.fromkeys(entry.value for entry in recipe["requiresServices"].elements())
            if names:
                pane["requiresServices"] = [self._services[name] for name in names]
        return pane


class Recipe(TypedDict, total=False):
    managedAgent: str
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
    managedAgent: NotRequired[str]
    workspaceGeneration: NotRequired[str]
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
