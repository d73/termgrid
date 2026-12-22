"""Resolve a JSONC layout and its launch recipes without starting or writing anything."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NotRequired, TypedDict

from backend.config_defaults import load_defaults_document
from backend.config_expansion import (
    IDENTIFIER,
    environment,
)
from backend.config_fields import (
    ID,
    Bindings,
    ExpandedString,
    Field,
    Settings,
    check_setting_names,
    make_id,
    optional,
    require,
    section_members,
    validate_id,
    variable_references,
)
from backend.jsonc import Document, LayoutConfigError, identity, patch
from backend.pane_catalog import Catalog, PaneDefinition, expands_variables
from backend.pane_workspace import check_workspace_directory, pane_job_title
from backend.paths import (
    app_root,
    layout_catalog_path,
    managed_team,
    profile_data_dir,
    resolve_catalog_path,
    shared_defaults_path,
)
from backend.web_workspace import BUILDER_URL, web_url

LAYOUT_SELECTORS = {"template_file", "config_file"}
LAYOUT_FIELDS = LAYOUT_SELECTORS | {
    "profile", "port", "workspaces", "settings", "activeWorkspace", "keep_running_without_browser", "startup_cmd",
}
RESERVED_LAYOUT_VARIABLES = {"APP", "name", "scratch", "job_title"}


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
                environ=config.catalog.environ, defaults=config._defaults_document or config._defaults,
                       source=source,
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
                       environ=config.catalog.environ, defaults=config._defaults_document or config._defaults,
                       source=source,
                       allow_missing_workspaces=allow_missing_workspaces,
                       catalog_snapshot=config.catalog if path is None else None, retained_variables=config._variables)


class Workspace(TypedDict):
    id: str
    type: NotRequired[str]
    host: NotRequired[str]
    url: NotRequired[str]
    name: str
    layout: dict[str, dict[str, int]]
    maximized: str | None
    layoutStyle: NotRequired[str]
    minColumnWidthPx: NotRequired[int]
    minRowHeightPx: NotRequired[int]
    sidePane: NotRequired[str]
    sideWidth: NotRequired[int]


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
    panes: list[PaneDefinition]
    workspaces: list[Workspace]
    settings: dict
    settings_defaults: dict
    catalog: Catalog
    _variables: frozenset[str] = field(repr=False)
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
    check_setting_names(fields)
    template = bindings.resolve(require(fields, "template", location))
    entry_id = fields.pop("id", None)
    single, group = fields.pop("name", None), fields.pop("names", None)
    if (single is None) == (group is None) or (group is not None and entry_id is not None):
        raise location.error("use one pane name or a group of names; only single panes may declare an ID")
    if group is not None:
        names = group.elements()
        if not names:
            raise group.error("names needs at least one pane name")
    else:
        names = [single]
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


WORKSPACE_LAYOUT_OPTIONS = ("layoutStyle", "minColumnWidthPx", "minRowHeightPx", "sidePane", "sideWidth")


def workspace_layout_option_error(key, value):
    if key == "sidePane":
        if not isinstance(value, str) or not re.fullmatch(r"builder|chat:[A-Za-z0-9._-]{0,100}", value):
            return "Choose Team Builder or a valid chatroom."
    elif key == "sideWidth":
        if type(value) is not int or not 20 <= value <= 80:
            return "Side pane width must be between 20 and 80 percent."
    elif key == "layoutStyle":
        if value not in ("auto-retile", "columns", "rows"):
            return "layoutStyle must be auto-retile, columns or rows"
    elif type(value) is not int or not 1 <= value <= 2**53 - 1:
        return f"{key} must be a positive whole-pixel value within the safe integer range"
    return None


def resolve_workspaces(location, catalog, bindings, workspace_setup=None, *, offline=False):
    panes: list[PaneDefinition] = []
    workspaces: list[Workspace] = []
    pane_names, pane_ids, space_names, space_ids = set(), set(), set(), set()
    locations = {}
    sources = {}
    instruction_sources = {}
    for workspace in location.elements():
        fields = workspace.members()
        check_setting_names(fields)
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
        kind = bindings.resolve(fields["type"]).text() if "type" in fields else None
        if kind not in (None, "web", "chrome", "webview2"):
            raise fields["type"].error("expected chrome, webview2 or web")
        host = kind if kind in ("chrome", "webview2") else None
        if "url" in fields and kind is None:
            raise fields["url"].error("a URL requires type web, chrome or webview2")
        if "port" in fields and "url" not in fields:
            raise fields["port"].error("a workspace port requires a URL")
        if kind == "web" or "url" in fields:
            url = bindings.resolve(require(fields, "url", workspace))
            port = bindings.resolve(fields["port"]).value if "port" in fields else None
            try:
                if "port" in fields and port is None:
                    raise ValueError("port cannot be null")
                destination = web_url(url.text(), port)
            except ValueError as exc:
                raise url.error(str(exc)) from exc
            if "panes" in fields and fields["panes"].value != []:
                raise fields["panes"].error("a web workspace cannot contain terminal panes")
            if "layout" in fields and fields["layout"].value != {}:
                raise fields["layout"].error("a web workspace requires an empty layout")
            if "maximized" in fields and fields["maximized"].value is not None:
                raise fields["maximized"].error("web workspaces have no panes to maximize")
            if fields.keys() - {"workspace", "id", "type", "url", "port", "panes", "layout", "maximized"}:
                raise workspace.error("unsupported web workspace field")
            if destination == BUILDER_URL and any(space.get("url") == BUILDER_URL for space in workspaces):
                raise url.error("only one Team Builder workspace is allowed")
            page: Workspace = {"id": space_id, "name": name, "type": "web", "url": destination,
                               "layout": {}, "maximized": None}
            if host:
                page["host"] = host
            workspaces.append(page)
            continue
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
                pane = catalog.resolve_pane(template, title, overrides, pane_id, reference, workspace_setup,
                                            job_title=job_title, override_bindings=bindings, offline=offline)
                instruction_sources[pane_id] = job_title or reference
                pane_names.add(title.casefold())
                pane_ids.add(pane_id.casefold())
                locations[pane_id] = catalog.readiness_location(template, overrides, entry)
                sources[pane_id] = (entry.value, index)
                ordered.append(pane_id)
                panes.append(pane)
        if "layout" in fields:
            fields["layout"] = bindings.resolve(fields["layout"])
        layout = workspace_geometry(fields, ordered)
        maximized = bindings.resolve(fields["maximized"]).value if "maximized" in fields else None
        if maximized is not None and maximized not in ordered:
            raise fields["maximized"].error("maximized must reference a pane ID in this workspace")
        resolved: Workspace = {"id": space_id, "name": name, "layout": layout, "maximized": maximized}
        if "sidePane" in options:
            resolved["sidePane"] = options["sidePane"]
        if "sideWidth" in options:
            resolved["sideWidth"] = options["sideWidth"]
        if "layoutStyle" in options:
            resolved["layoutStyle"] = options["layoutStyle"]
        if "minColumnWidthPx" in options:
            resolved["minColumnWidthPx"] = options["minColumnWidthPx"]
        if "minRowHeightPx" in options:
            resolved["minRowHeightPx"] = options["minRowHeightPx"]
        if host:
            resolved["host"] = host
        workspaces.append(resolved)
    if not workspaces:
        raise location.error("a layout needs at least one workspace")

    pane_by_id = {pane["id"]: pane for pane in panes}
    pane_by_name = {pane["title"]: pane["id"] for pane in panes}
    for pane in panes:
        if "readyAfter" not in pane:
            continue
        dependencies = {}
        for target in pane["readyAfter"]:
            dependency = target if target in pane_by_id else pane_by_name.get(target)
            if dependency is None:
                raise locations[pane["id"]].error("readyAfter references an unknown pane")
            dependencies[dependency] = None
        pane["readyAfter"] = list(dependencies)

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
        case ("workspaces", _, "panes", _, key):
            return key not in ("name", "names", "id", "template") and not expands_variables(key)
        case _:
            return False


def reject_legacy_rules_file(fields):
    for key, location in fields.items():
        if not key.endswith("_rules_file"):
            continue
        # Layout variables can also name files. Keep explicitly referenced variables valid.
        if any(key in variable_references(item, skip=literal_layout_field) for item in fields.values()):
            continue
        raise location.error(f"Place rules.txt beside the layout and remove the {key} field.")


def layout_fields(location, retained_variables=()):
    members = location.members()
    reject_legacy_rules_file(members)
    fields, declarations = {}, {}
    for key, item in members.items():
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
    check_setting_names(declarations)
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
    field_name = f"{selector.trail[-1]!r} field" if selector is not None else "catalog override"
    try:
        if override is not None:
            path = override
        elif selector is not None:
            path = layout_catalog_path(root, location.document.path, selector.text())
        else:
            path = shared_defaults_path(root)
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


def layout_bindings(location, root, environ, defaults, catalog_path, catalog_snapshot, retained_variables):
    fields, variables = layout_fields(location, retained_variables)
    selector_bindings = Bindings(root, environ, variables)
    selector = catalog_selector(fields, selector_bindings)
    override = resolve_catalog_path(root, Path(catalog_path)) if catalog_path is not None else None
    defaults_document = defaults if isinstance(defaults, Document) else None
    if defaults is None:
        defaults_document = load_defaults_document(root)
    if defaults_document is not None:
        defaults = defaults_document.root.value
    catalog = catalog_snapshot
    if catalog is None:
        catalog = load_selected_catalog(selector, location, override, root, environ, defaults_document)
    bindings = bind_layout(catalog, selector_bindings)
    return fields, bindings, catalog, selector, override, defaults, defaults_document


def load_layout(layout_path, catalog_path=None, *, root=None, environ=None, defaults=None, source=None,
                prepare_workspaces=False, allow_missing_workspaces=None, catalog_snapshot=None, retained_variables=(),
                offline=False):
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
    if allow_missing_workspaces is None:
        allow_missing_workspaces = bool(startup_cmd) or managed_team(root, path) is not None
    workspace_setup = [] if prepare_workspaces or allow_missing_workspaces else None
    panes, workspaces, pane_sources, instruction_sources = resolve_workspaces(
        require(fields, "workspaces", location), catalog, bindings, workspace_setup, offline=offline,
    )
    active_error = "activeWorkspace must reference a workspace ID"
    active = optional(fields, "activeWorkspace", str, workspaces[0]["id"], error=active_error)
    if not any(active == workspace["id"] for workspace in workspaces):
        raise fields.get("activeWorkspace", location).error(active_error)
    raw_settings = fields["settings"].members() if "settings" in fields else {}
    check_setting_names(raw_settings)
    for reserved in {"version", "workspaces", "activeWorkspaceId"} & raw_settings.keys():
        raise raw_settings[reserved].error(f"settings cannot override derived field {reserved!r}")
    default_settings = defaults.get("settings", {})
    if default_settings:
        stock = defaults_document or Document(path, json.dumps({"settings": default_settings}))
        stock_fields = Field(stock, stock.root).at("settings")
        if isinstance(default_settings, dict):
            check_setting_names(stock_fields.members())
        default_bindings = (Bindings(root, environ, section_members(Field(stock, stock.root).members(), "variables"))
                            if defaults_document is not None else catalog.bindings)
        default_settings = default_bindings.resolve(stock_fields).value
    if not isinstance(default_settings, dict):
        raise location.error("expected default settings to be an object")
    settings = Settings(default_settings | {key: item.value for key, item in raw_settings.items()}, "settings")
    if "paneNicknames" in settings:
        labels = settings["paneNicknames"]
        if not isinstance(labels, dict) or any(
            not isinstance(label, str) or not label.strip() or len(label) > 80
            or any(ord(char) < 32 for char in label) for label in labels.values()
        ):
            raise location.error("Pane nicknames must be single-line text of at most 80 characters.")
    if "saveLayoutOnEdit" in settings:
        raise raw_settings.get("saveLayoutOnEdit", location).error(
            "Remove saveLayoutOnEdit. Layout edits save automatically in profile state.")
    settings.update(version=1, workspaces=workspaces, activeWorkspaceId=active)
    if prepare_workspaces and workspace_setup is not None:
        for paths, cwd_location in workspace_setup:
            for path in paths:
                check_workspace_directory(path, cwd_location, create=True)
    return LayoutConfig(
        path=path,
        source=document.source,
        raw=document.object_value(),
        profile=profile,
        port=port,
        data_dir=data_dir,
        keep_running_without_browser=keep_running,
        startup_cmd=startup_cmd,
        panes=panes,
        workspaces=workspaces,
        settings=settings,
        settings_defaults=default_settings,
        catalog=catalog,
        _variables=frozenset(bindings.variables.keys() - catalog.variables.keys()),
        _document=document,
        _defaults=defaults,
        _defaults_document=defaults_document,
        _catalog_override=override,
        catalog_selector=selector.text() if selector is not None else None,
        pane_sources=pane_sources,
        instruction_sources=instruction_sources,
    )
