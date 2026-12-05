"""Keep one selected layout and its browser revision consistent with disk."""

from copy import deepcopy
import secrets

from backend.layout_config import WORKSPACE_LAYOUT_OPTIONS, auto_tile, load_layout, rebuild_layout
from backend.paths import layout_catalog_path
from backend.state_io import write_text


class LayoutConflict(ValueError):
    pass


class LayoutRuntime:
    def __init__(self, path, root, *, allow_missing_workspaces=False):
        self.root = root
        self.config = load_layout(path, root=self.root, allow_missing_workspaces=allow_missing_workspaces)
        self.path = self.config.path
        self.disk_config = self.config
        self.layout_bytes = self.config.source.encode('utf-8')
        self.catalog_path = self.config.catalog.path
        self.catalog_bytes = self.config.catalog.source.encode('utf-8')
        self.check_disk()
        self.revision = secrets.token_urlsafe(18)

    def check_disk(self):
        try:
            selector = self.disk_config.raw.get('template_file')
            selected_catalog = (self.catalog_path if selector is None
                                else layout_catalog_path(self.root, self.path, selector))
            unchanged = (self.path.read_bytes() == self.layout_bytes
                         and selected_catalog == self.catalog_path
                         and selected_catalog.read_bytes() == self.catalog_bytes)
        except OSError as exc:
            raise LayoutConflict('The layout or catalog became unreadable. Restart TermGrid after restoring it.') from exc
        if not unchanged:
            raise LayoutConflict('The layout or catalog was edited on disk. Restart TermGrid to load the changes.')

    def check_revision(self, revision):
        if revision != self.revision:
            raise LayoutConflict('The layout changed in another tab. Reload the latest layout and retry.')

    def settings(self):
        return deepcopy({'saveLayoutOnEdit': True, **self.config.settings})

    def commit(self, raw, *, validate=None):
        if raw == self.config.raw:
            return
        preferences = raw.get('settings', {})
        persisted = raw
        if preferences.get('saveLayoutOnEdit', self.config.settings['saveLayoutOnEdit']) is False:
            persisted = deepcopy(self.disk_config.raw)
            if 'settings' in raw:
                persisted['settings'] = deepcopy(preferences)
            else:
                persisted.pop('settings', None)
        writes_layout = persisted != self.disk_config.raw
        if writes_layout:
            self.check_disk()
        base = self.disk_config if persisted == raw else self.config
        candidate = rebuild_layout(base, raw)
        if validate is not None:
            validate(candidate)
        if writes_layout:
            disk_config = candidate if persisted == raw else rebuild_layout(self.disk_config, persisted)
            write_text(self.path, disk_config.source, before_replace=self.check_disk)
            self.disk_config = disk_config
            self.layout_bytes = disk_config.source.encode('utf-8')
        self.config = candidate
        self.revision = secrets.token_urlsafe(18)

    def raw_workspaces(self):
        return {space['id']: raw for space, raw in zip(self.config.workspaces, self.config.raw['workspaces'], strict=True)}

    def pane_entries(self, entries):
        by_name = {pane['title']: pane['id'] for pane in self.config.panes}
        for entry in entries:
            if isinstance(entry, str):
                yield entry, [by_name[entry]]
            elif 'names' in entry:
                yield entry, [by_name[name] for name in entry['names']]
            else:
                yield entry, [by_name[entry['name']]]

    def settings_update(self, settings):
        raw = deepcopy(self.config.raw)
        before = self.settings()
        original = self.raw_workspaces()
        by_id = {space['id']: space for space in before['workspaces']}
        original_panes = [group for space in original.values() for group in self.pane_entries(space['panes'])]
        groups = {pane_id: (entry, members) for entry, members in original_panes for pane_id in members}
        declarations = {pane['id']: pane for pane in self.config.panes}
        raw['workspaces'] = []
        for space in settings['workspaces']:
            workspace_id, name, layout = space['id'], space['name'], space['layout']
            old = original.get(workspace_id)
            previous = by_id.get(workspace_id)
            edited = deepcopy(old) if old is not None else {'workspace': name, 'id': workspace_id, 'panes': []}
            if (previous is None or name != previous['name']):
                edited.update(workspace=name, id=workspace_id)
            placed = set(layout)
            if previous is None or placed != set(previous['layout']):
                entries, emitted = [], set()
                for pane_id in layout:
                    if pane_id in emitted:
                        continue
                    if pane_id not in groups:
                        raise ValueError(f'Unknown pane {pane_id!r} in workspace')
                    entry, members = groups[pane_id]
                    if placed.issuperset(members):
                        entries.append(entry)
                        emitted.update(members)
                    else:
                        pane = declarations[pane_id]
                        entries.append(self.single_entry(entry, pane))
                        emitted.add(pane_id)
                edited['panes'] = entries
            if previous is None or layout != previous['layout']:
                edited['layout'] = layout
            for key in WORKSPACE_LAYOUT_OPTIONS:
                if key not in space:
                    edited.pop(key, None)
                elif space[key] != (previous or {}).get(key):
                    if key == 'layoutStyle' and space[key] == 'auto-retile':
                        edited.pop(key, None)
                        continue
                    edited[key] = space[key]
            maximized = space.get('maximized')
            if maximized != (previous or {}).get('maximized'):
                edited['maximized'] = maximized
            raw['workspaces'].append(edited)
        first_workspace = next(iter(settings['workspaces']), {})
        if 'activeWorkspaceId' in settings:
            active = settings['activeWorkspaceId']
        else:
            active = before['activeWorkspaceId']
            if not any(space['id'] == active for space in settings['workspaces']):
                active = first_workspace.get('id')
        if active is None:
            raw.pop('activeWorkspace', None)
        elif active != raw.get('activeWorkspace', first_workspace.get('id')):
            raw['activeWorkspace'] = active
        for key, value in settings.items():
            if key not in {'workspaces', 'activeWorkspaceId', 'version'} and value != before.get(key):
                raw.setdefault('settings', {})[key] = value
        return raw

    @staticmethod
    def single_entry(entry, pane):
        fields = {} if isinstance(entry, str) else {key: val for key, val in entry.items() if key != 'names'}
        return {**fields, 'id': pane['id'], 'name': pane['title'], 'template': pane['template']}

    def pane_add(self, workspace_id, workspace_name, pane):
        raw = deepcopy(self.config.raw)
        workspaces = self.raw_workspaces()
        if workspace_id in workspaces:
            index = list(workspaces).index(workspace_id)
            edited = raw['workspaces'][index]
            layout = self.config.workspaces[index]['layout']
        else:
            if not isinstance(workspace_name, str) or not workspace_name.strip():
                raise ValueError('Choose an existing workspace or enter a new workspace name')
            edited = {'workspace': workspace_name, 'id': workspace_id, 'panes': []}
            raw['workspaces'].append(edited)
            raw['activeWorkspace'] = workspace_id
            layout = {}
        ordered = sorted(layout, key=lambda pane_id: (layout[pane_id]['y'], layout[pane_id]['x']))
        edited['panes'].append(pane)
        edited['layout'] = auto_tile([*ordered, pane['id']])
        if 'maximized' in edited:
            edited['maximized'] = None
        return raw

    def pane_update(self, pane, changes):
        raw = deepcopy(self.config.raw)
        by_id = {item['id']: item for item in self.config.panes}
        target = pane['id']
        if target not in by_id:
            raise ValueError('Pane is no longer in the selected layout')
        edits = {target: changes}
        if changes['name'] != pane['title'] and pane['title'] != target:
            for item in by_id.values():
                dependencies = item.get('readyAfter', [])
                if target in dependencies:
                    edits[item['id']] = {'readyAfter': dependencies}
        for space in raw['workspaces']:
            entries = []
            for entry, members in self.pane_entries(space['panes']):
                if edits.keys().isdisjoint(members):
                    entries.append(entry)
                else:
                    entries.extend(self.single_entry(entry, by_id[pane_id]) | edits.get(pane_id, {})
                                   for pane_id in members)
            space['panes'] = entries
        return raw
