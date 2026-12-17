"""Load pane templates and resolve launch recipes, workspaces and service requirements."""

import json
import os
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from backend.catalog_services import resolve_services
from backend.config_defaults import load_defaults_document
from backend.config_expansion import (
    DEFER_PANE_VALUE,
    IDENTIFIER,
)
from backend.config_fields import (
    ID,
    Bindings,
    Field,
    Settings,
    check_setting_names,
    make_id,
    require,
    section_members,
    variable_references,
)
from backend.jsonc import Document
from backend.pane_workspace import check_workspace_directory, pane_job_title, pane_workspace_paths, workspace_name
from backend.recipe_validation import check_recipe, executable_candidates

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


def wrapper_root(path: Path) -> Path:
    """An installation named scripts takes precedence over a containing checkout."""
    parent = path.parent
    if (parent / "aichat/wrappers/managed.py").is_file():
        return parent
    if parent.name.casefold() == "scripts":
        return parent.parent
    return parent


def aichat_wrapper(path: Path) -> Path:
    """Prefer an explicitly configured script across both aiChat layouts."""
    if path.name.lower() != "wrapper.py" or not path.is_absolute() or path.exists():
        return path
    root = wrapper_root(path)
    alternate = root / ("scripts/wrapper.py" if root == path.parent else "wrapper.py")
    if (root / "aichat/wrappers/managed.py").is_file() and alternate.is_file():
        return alternate
    return path


def resolve_path(value, base):
    path = Path(value)
    return (base / path).resolve()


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
            check_setting_names(overrides)
            entry = ExtendedRecipe(entry.document, entry.node, overrides, trail=entry.trail)
        selected[name] = local.get(name, entry)
    return selected


def expands_variables(key):
    # Only interpolate typed launch fields. Metadata and shell source stay literal.
    return key != "startupCommand" and (key in Recipe.__annotations__ or key in ("argsAppend", "template_type"))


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
            if expands_variables(key):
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
        check_setting_names(fields)
        extends = fields.get("extends")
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
        self._services = resolve_services(self.bindings, services)
        self._types = {name: self.inherit(location, (name,)) for name, location in self.types.items()}
        self._recipes = {name: Settings(self.inherit(location, ()), "recipe") for name, location in recipes.items()}
        previews = {}
        for name, recipe in self._recipes.items():
            require(recipe, "executable", recipes[name])
            previews[name] = self.preview_recipe(recipe)
        for recipe in self._types.values():
            self.preview_recipe(recipe)
        self.templates = {
            name: Settings({key: location.value for key, location in recipe.items()}, "recipe")
            for name, recipe in self._recipes.items()
        }
        self.metadata = self.build_metadata(previews)

    def build_metadata(self, previews):
        metadata = []
        for name, fields in previews.items():
            recipe = cast(Recipe, Settings({key: location.value for key, location in fields.items()}, "recipe"))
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
                    if expands_variables(key)
                ),
                "usesJobTitle": self.uses_job_title(self._recipes[name]),
                "configurable": recipe.get("configurable", False),
                "other": recipe.get("other", False),
            })
        return metadata

    def uses_job_title(self, recipe):
        pending = [reference for key, location in recipe.items() if expands_variables(key)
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
            fields[key] = location if not expands_variables(key) else bindings.resolve(
                location, folder if key == "cwd" else name, job_title=job_title, pane_location=pane_location,
                scratch_name=folder,
            )
        check_recipe(fields, self._services, self.root, self.environ)
        return Settings(fields, "recipe")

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
        return self.resolve_pane(template, name, fields, pane_id, location, job_title=title)

    def readiness_location(self, template, overrides, fallback):
        return overrides.get("readyAfter", self._recipes[template].get("readyAfter", fallback))

    def resolve_pane(self, template, name, overrides, pane_id, location, workspace_setup=None, *,
                      job_title=None, override_bindings=None, offline=False):
        """Resolve source-located fields for a layout entry or an Add Pane request."""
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
        args = items("args")
        wrapper = Path(args[0]) if args and Path(args[0]).name.lower() == "wrapper.py" else None
        selected = aichat_wrapper(wrapper) if wrapper else None
        if selected and selected != wrapper:
            args[0] = str(selected)
        if "requires" in recipe:
            for item in recipe["requires"].elements():
                required_path = resolve_path(item.value, base)
                if selected and wrapper and wrapper.is_absolute() and required_path == wrapper.resolve():
                    required_path = selected
                if not offline and not required_path.exists():
                    raise item.error(f"required path does not exist: {item.describe(required_path)}")
        path_prepend = [str(resolve_path(entry, base)) for entry in items("pathPrepend")]
        env_fields = recipe["env"].members() if "env" in recipe else {}
        env = {key: item.value for key, item in env_fields.items()}
        env_path = next((value for key, value in env.items() if key.upper() == "PATH"), self.environ.get("PATH", ""))
        search = os.pathsep.join([*path_prepend, *env_path.split(os.pathsep)])
        executable_field = recipe["executable"]
        candidates = executable_candidates(executable_field)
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
                "command": [executable, *args], "cwd": str(cwd), "autoStart": value("autoStart", True),
                "ptyBridge": value("ptyBridge", False), "env": env, "pathPrepend": path_prepend}
        command = pane["command"]
        is_wrapper = len(command) >= 2 and Path(command[1]).name.lower() == "wrapper.py"
        if is_wrapper or "managedAgent" in recipe or "mode" in recipe:
            source = recipe.get("managedAgent", executable_field)
            providers = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
            provider = providers.get(command[2]) if is_wrapper and len(command) >= 3 else None
            if (not provider or kind != "pane" or not pane["ptyBridge"] or value("elevated", False)
                    or ("managedAgent" in recipe and recipe["managedAgent"].value != provider)):
                raise source.error("Agent panes require a matching non-elevated aiChat wrapper and ptyBridge")
            client = wrapper_root(Path(command[1])) / "aichat/wrappers/managed.py"
            if not offline and not client.is_file():
                raise source.error("Update aiChat before launching agents")
            pane["managedAgent"] = provider
            pane["mode"] = value("mode", "stream")
            pane["verbosity"] = value("verbosity", "verbose")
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
    verbosity: str
    workspaceGeneration: str
    mode: str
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
    verbosity: NotRequired[str]
    mode: NotRequired[str]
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
