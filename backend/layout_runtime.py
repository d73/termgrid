"""Keep one selected layout and its browser revision consistent with disk."""

from copy import deepcopy
from hashlib import sha256
import json
import logging
from pathlib import Path
import secrets

from backend.config_expansion import EnvironmentText
from backend.layout_config import WORKSPACE_LAYOUT_OPTIONS, auto_tile, load_layout, rebuild_layout
from backend.paths import (
    DEFAULT_LAYOUT,
    PERSONAL_DEFAULT_LAYOUT,
    layout_catalog_path,
    layouts_dir,
    personal_default_layout,
    shipped_default_layout,
)
from backend.state_io import write_bytes, write_text


log = logging.getLogger(__name__)


class LayoutConflict(ValueError):
    pass


class LayoutRuntime:
    def __init__(self, path, root, *, allow_missing_workspaces=False, session_dir=None):
        self.root = Path(root).resolve()
        self.config = load_layout(path, root=self.root, allow_missing_workspaces=allow_missing_workspaces)
        # The control record identifies the launch path for the lifespan of the instance.
        self.path = self.config.path
        self.disk_config = self.config
        self.layout_bytes = self.config.source.encode('utf-8')
        self.catalog_path = self.config.catalog.path
        self.catalog_bytes = self.config.catalog.source.encode('utf-8')
        self.check_disk()
        self.session_path = (session_dir or self.config.data_dir) / 'layout-session.json'
        self.config = self.restore_session(allow_missing_workspaces)
        self.last_selection = self.selection(self.config)
        self.revision = secrets.token_urlsafe(18)

    def check_disk(self):
        path = self.disk_config.path
        self.check_personal_target(path)
        try:
            selector = self.disk_config.catalog_selector
            selected_catalog = (self.catalog_path if selector is None
                                else layout_catalog_path(self.root, path, selector))
            unchanged = (path.read_bytes() == self.layout_bytes
                         and selected_catalog == self.catalog_path
                         and selected_catalog.read_bytes() == self.catalog_bytes)
        except (OSError, ValueError) as exc:
            raise LayoutConflict('The layout or catalog became unreadable. Restart TermGrid after restoring it.') from exc
        if not unchanged:
            raise LayoutConflict('The layout or catalog was edited on disk. Restart TermGrid to load the changes.')

    def check_revision(self, revision):
        if revision != self.revision:
            raise LayoutConflict('The layout changed in another tab. Reload the latest layout and retry.')

    def settings(self):
        return deepcopy({'saveLayoutOnEdit': True, **self.config.settings})

    @staticmethod
    def selection(config):
        return {
            'activeWorkspaceId': config.settings['activeWorkspaceId'],
            'maximized': {space['id']: space['maximized'] for space in config.workspaces},
        }

    @staticmethod
    def session_identity(config):
        return {'version': 1, 'layout': str(config.path),
                'layoutHash': sha256(config.source.encode('utf-8')).hexdigest()}

    def restore_session(self, allow_missing_workspaces):
        config = self.disk_config
        try:
            record = json.loads(self.session_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return config
        if not isinstance(record, dict) or any(
            record.get(key) != value for key, value in self.session_identity(config).items()
        ):
            return config
        raw = deepcopy(config.raw)
        active = record.get('activeWorkspaceId')
        if active != config.settings['activeWorkspaceId'] and any(space['id'] == active for space in config.workspaces):
            raw['activeWorkspace'] = active
        maximized = record.get('maximized')
        if isinstance(maximized, dict):
            for entry, workspace in zip(raw['workspaces'], config.workspaces, strict=True):
                selected = maximized.get(workspace['id'], workspace['maximized'])
                if selected != workspace['maximized'] and (
                    selected is None or isinstance(selected, str) and selected in workspace['layout']
                ):
                    entry['maximized'] = selected
        if raw == config.raw:
            return config
        return rebuild_layout(config, raw, allow_missing_workspaces=allow_missing_workspaces)

    def preset_raw(self, candidate):
        """Save the edited geometry and preferences with the existing startup preset."""
        raw = deepcopy(candidate.raw)
        if 'profile' in self.disk_config.raw:
            raw['profile'] = self.disk_config.raw['profile']
        before = {space['id']: entry for space, entry in
                  zip(self.disk_config.workspaces, self.disk_config.raw['workspaces'], strict=True)}
        startup = self.disk_config.settings['activeWorkspaceId']
        first = candidate.workspaces[0]['id']
        if not any(space['id'] == startup for space in candidate.workspaces):
            startup = first
        if ('activeWorkspace' in self.disk_config.raw
                and startup == self.disk_config.settings['activeWorkspaceId']):
            raw['activeWorkspace'] = self.disk_config.raw['activeWorkspace']
        elif 'activeWorkspace' in self.disk_config.raw or startup != first:
            active_entry = next(entry for entry, space in zip(raw['workspaces'], candidate.workspaces, strict=True)
                                if space['id'] == startup)
            raw['activeWorkspace'] = active_entry.get('id', startup)
        else:
            raw.pop('activeWorkspace', None)
        before_spaces = {space['id']: space for space in self.disk_config.workspaces}
        private_ids = {pane['id'] for pane in candidate.panes if isinstance(pane['id'], EnvironmentText)}
        for entry, space in zip(raw['workspaces'], candidate.workspaces, strict=True):
            old = before.get(space['id'], {})
            if private_ids.intersection(entry.get('layout', {}).keys() - old.get('layout', {}).keys()):
                raise LayoutConflict('Use literal pane IDs before saving a grid with IDs supplied by environment variables.')
            if 'maximized' in old and (before_spaces[space['id']]['maximized'] is None
                                      or before_spaces[space['id']]['maximized'] in space['layout']):
                entry['maximized'] = old['maximized']
            else:
                entry.pop('maximized', None)
        return raw

    def check_personal_target(self, path):
        if path == layouts_dir(self.root) / PERSONAL_DEFAULT_LAYOUT and self.personal_target() != path:
            raise LayoutConflict(f'The personal layout path changed: {path}')

    def personal_target(self):
        try:
            return personal_default_layout(self.root)
        except (OSError, ValueError) as exc:
            raise LayoutConflict(str(exc)) from exc

    def save_preset(self, persisted):
        path = self.disk_config.path
        if path == self.root / 'config' / DEFAULT_LAYOUT or path == layouts_dir(self.root) / DEFAULT_LAYOUT:
            if path.parent == self.root / 'config':
                shipped_default_layout(self.root)
            target = self.personal_target()
            persisted.setdefault('profile', self.disk_config.profile)
            copy = rebuild_layout(self.disk_config, persisted, path=target)
            if copy.catalog.path != self.catalog_path:
                raise LayoutConflict(f'The personal layout would select a different catalog: {target}')

            def check_first_save():
                self.check_disk()
                self.check_personal_target(target)

            check_first_save()
            target.parent.mkdir(exist_ok=True)
            self.check_personal_target(target)
            try:
                write_bytes(target, copy.source.encode('utf-8'), before_replace=check_first_save, replace=False)
            except FileExistsError as exc:
                raise LayoutConflict(f'The personal layout already exists. Restart TermGrid to load it: {target}') from exc
            return copy
        candidate = rebuild_layout(self.disk_config, persisted)
        write_text(path, candidate.source, before_replace=self.check_disk)
        return candidate

    def save_session(self, config, selection):
        if selection == self.selection(config) and not self.session_path.exists():
            return
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        record = self.session_identity(config) | selection
        write_text(self.session_path, json.dumps(record) + '\n')

    def commit(self, raw, *, validate=None):
        if raw == self.config.raw:
            return
        candidate = rebuild_layout(self.config, raw)
        save_on_edit = candidate.settings['saveLayoutOnEdit']
        selection = self.selection(candidate) if save_on_edit else self.last_selection
        if save_on_edit:
            persisted = self.preset_raw(candidate)
        else:
            persisted = deepcopy(self.disk_config.raw)
            if 'settings' in raw:
                persisted['settings'] = deepcopy(raw['settings'])
            else:
                persisted.pop('settings', None)
        writes_layout = persisted != self.disk_config.raw
        if writes_layout or save_on_edit:
            self.check_disk()
        if validate is not None:
            validate(candidate)
        if writes_layout:
            disk_config = self.save_preset(persisted)
            self.disk_config = disk_config
            self.layout_bytes = disk_config.source.encode('utf-8')
        if writes_layout or selection != self.last_selection:
            try:
                self.save_session(self.disk_config, selection)
            except OSError:
                if not writes_layout:
                    raise
                # The preset is already on disk. Report that save as successful; its new
                # hash prevents a stale selection record from overriding it on restart.
                log.warning('Could not save TermGrid session selection at %s', self.session_path, exc_info=True)
            else:
                self.last_selection = selection
        self.config = candidate
        self.revision = secrets.token_urlsafe(18)

    def raw_workspaces(self):
        return {space['id']: raw for space, raw in zip(self.config.workspaces, self.config.raw['workspaces'], strict=True)}

    def pane_entries(self, entries):
        for entry in entries:
            yield entry, [pane_id for pane_id, (source, _) in self.config.pane_sources.items() if source == entry]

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
                edited['maximized'] = self.pane_reference(maximized)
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
        elif active != before['activeWorkspaceId'] or (
                'activeWorkspace' not in raw and active != first_workspace.get('id')):
            raw['activeWorkspace'] = self.workspace_reference(active)
        for key, value in settings.items():
            if key not in {'workspaces', 'activeWorkspaceId', 'version'} and value != before.get(key):
                authored = raw.setdefault('settings', {})
                authored[key] = self.keep_authored(authored.get(key), before.get(key), value)
        return raw

    @classmethod
    def keep_authored(cls, source, previous, value):
        if value == previous and source is not None:
            return source
        if isinstance(source, dict) and isinstance(previous, dict) and isinstance(value, dict):
            return {key: cls.keep_authored(source.get(key), previous.get(key), item)
                    for key, item in value.items()}
        if isinstance(source, list) and isinstance(previous, list) and isinstance(value, list):
            return [cls.keep_authored(source[i], previous[i], item) if i < min(len(source), len(previous)) else item
                    for i, item in enumerate(value)]
        return value

    def workspace_reference(self, workspace_id):
        return self.raw_workspaces().get(workspace_id, {}).get('id', workspace_id)

    def pane_reference(self, pane_id):
        if pane_id is None:
            return None
        source, index = self.config.pane_sources[pane_id]
        pane = next(pane for pane in self.config.panes if pane['id'] == pane_id)
        if isinstance(source, str):
            return source if pane_id == pane['title'] else pane_id
        if 'id' in source:
            return source['id']
        if pane_id == pane['title']:
            return source['names'][index] if 'names' in source else source['name']
        return pane_id

    def single_entry(self, entry, pane):
        if isinstance(entry, str):
            return {'name': entry, 'template': entry}
        fields = {key: val for key, val in entry.items() if key != 'names'}
        if 'names' in entry:
            _, index = self.config.pane_sources[pane['id']]
            fields['name'] = entry['names'][index]
        return fields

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
        current = {'name': pane['title'], 'template': pane['template'], 'autoStart': pane['autoStart'],
                   'cwd': pane['cwd'], 'startupCommand': pane.get('startupCommand', ''),
                   'elevated': pane.get('elevated', False)}
        changes = {key: value for key, value in changes.items() if value != current.get(key)}
        if not changes:
            return raw
        edits = {target: changes}
        if 'name' in changes and pane['title'] != target:
            for item in by_id.values():
                dependencies = item.get('readyAfter', [])
                if target in dependencies:
                    edits[item['id']] = {'readyAfter': [self.pane_reference(dep) for dep in dependencies]}
        for space in raw['workspaces']:
            entries = []
            for entry, members in self.pane_entries(space['panes']):
                if edits.keys().isdisjoint(members):
                    entries.append(entry)
                else:
                    for pane_id in members:
                        item = self.single_entry(entry, by_id[pane_id])
                        change = edits.get(pane_id, {})
                        if 'name' in change:
                            item.setdefault('id', self.pane_reference(pane_id))
                        entries.append(item | change)
            space['panes'] = entries
        return raw
