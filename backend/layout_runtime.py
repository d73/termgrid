"""Persist validated workspace edits in profile state without rewriting generated team files."""

import json
import secrets
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from backend.layout_config import WORKSPACE_LAYOUT_OPTIONS, auto_tile, load_layout, rebuild_layout
from backend.pane_workspace import check_workspace_directory, pane_workspace_paths
from backend.paths import (
    PERSONAL_DEFAULT_LAYOUT,
    layout_catalog_path,
    layouts_dir,
    managed_team,
    personal_default_layout,
)
from backend.state_io import write_text
from backend.team_activation import validate_profile
from backend.web_workspace import BUILDER_URL, CHAT_URL


# Match the portable Settings fields in static/settings-preferences.js.
PREFERENCE_KEYS = frozenset({
    'theme', 'terminalPalette', 'fontFamily', 'fontSize', 'cursorStyle', 'cursorBlink',
    'scrollback', 'copyOnSelection', 'showEmergencyStop', 'suitePreferences', 'confirmExit',
    'multilinePasteGuard', 'rightClick', 'managedTurnAction', 'attentionAlert',
})


class LayoutConflict(ValueError):
    pass


class LayoutRuntime:
    chat_port = None
    meeting_space = None

    def __init__(self, path, root, *, allow_missing_workspaces: bool | None = False, session_dir=None, restore=True):
        self.root = Path(root).resolve()
        self.project = None
        self.hidden_chat = None
        self.config = load_layout(path, root=self.root, allow_missing_workspaces=allow_missing_workspaces)
        # The control record identifies the launch path for the lifespan of the instance.
        self.path = self.config.path
        self.disk_config = self.config
        self.layout_bytes = self.config.source.encode('utf-8')
        self.catalog_path = self.config.catalog.path
        self.catalog_bytes = self.config.catalog.source.encode('utf-8')
        self.check_disk()
        profile = self.config.data_dir.name
        self.team_session = managed_team(self.root, self.path) is not None
        if self.team_session:
            session_dir = self.path.parent
        self.session_path = (session_dir or self.root / 'config' / 'state' / profile) / 'layout-session.json'
        self.legacy_session = None if session_dir else self.root / 'data' / profile / self.session_path.name
        self.session_bytes = self.read_session_bytes()
        if restore:
            self.config = self.restore_session(allow_missing_workspaces)
        self.last_selection = self.selection(self.config)
        self.revision = secrets.token_urlsafe(18)

    def skip_restored_chat(self):
        """Ignore session-added chat tabs for this launch. Preserve authored tabs."""
        authored = {s['id'] for s in self.disk_config.workspaces if s.get('url') == CHAT_URL}
        keep = [s for s in self.config.workspaces if s.get('url') != CHAT_URL or s['id'] in authored]
        if not keep or len(keep) == len(self.config.workspaces):
            return
        raw = deepcopy(self.config.raw)
        original = self.raw_workspaces()
        hidden = next(s for s in self.config.workspaces if s.get('url') == CHAT_URL and s['id'] not in authored)
        self.hidden_chat = dict(original[hidden['id']], id=hidden['id'], workspace=hidden['name'])
        raw['workspaces'] = [original[s['id']] for s in keep]
        if self.config.settings['activeWorkspaceId'] not in {s['id'] for s in keep}:
            raw['activeWorkspace'] = keep[0]['id']
        self.config = rebuild_layout(self.config, raw, allow_missing_workspaces=True)
        self.last_selection = self.selection(self.config)

    def open_chat_first(self, meeting_space):
        """Use the profile-bound endpoint, never a URL supplied as the meeting name."""
        title = meeting_space.strip()
        if not title or '${' in title:
            return
        raw = deepcopy(self.config.raw)
        entries = raw['workspaces']
        spaces = self.config.workspaces
        taken = {s['name'].casefold() for s in spaces if s.get('url') != CHAT_URL}
        suffix = 1
        while title.casefold() in taken:
            suffix += 1
            title = f'{meeting_space.strip()}-{suffix}'
        for index, space in enumerate(spaces):
            if space.get('url') == CHAT_URL:
                entries.insert(0, entries.pop(index))
                # Preserve a user rename saved in the profile session.
                if space['name'].casefold() == 'aichat':
                    entries[0].update(workspace=title, id=space['id'])
                raw['activeWorkspace'] = space['id']
                break
        else:
            used = {space[key].casefold() for space in spaces for key in ('id', 'name')}
            name = 'aiChat'
            suffix = 1
            while name.casefold() in used:
                suffix += 1
                name = f'aiChat-{suffix}'
            entries.insert(0, {'workspace': title, 'id': name, 'type': 'web',
                               'url': CHAT_URL})
            raw['activeWorkspace'] = name
        self.config = rebuild_layout(self.config, raw, allow_missing_workspaces=True)
        self.last_selection = self.selection(self.config)

    def open_team_workspaces(self, meeting_space):
        """Keep management available even when the team has no meeting tab."""
        if not meeting_space:
            self.skip_restored_chat()
        raw = deepcopy(self.config.raw)
        entries = raw["workspaces"]
        spaces = self.config.workspaces
        for index, space in enumerate(spaces):
            if space.get("url") == BUILDER_URL:
                entries.insert(0, entries.pop(index))
                break
        else:
            used = {space[key].casefold() for space in spaces for key in ("id", "name")}
            name, key, suffix = "Team Builder", "team-builder", 1
            while name.casefold() in used or key in used:
                suffix += 1
                name, key = f"Team Builder {suffix}", f"team-builder-{suffix}"
            entries.insert(0, {"workspace": name, "id": key, "type": "web", "url": BUILDER_URL})
        self.config = rebuild_layout(self.config, raw, allow_missing_workspaces=True)
        self.last_selection = self.selection(self.config)
        if meeting_space:
            self.open_chat_first(meeting_space)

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
        return deepcopy(self.config.settings)

    def selection(self, config):
        # Store overrides only. Unchanged fields continue to inherit profile defaults.
        overrides = {key: value for key, value in config.raw.get('settings', {}).items()
                     if key in PREFERENCE_KEYS and value != self.disk_config.raw.get('settings', {}).get(key)}
        # Keep layout-dependent fields separate from portable preferences.
        saved = {}
        workspaces = config.raw['workspaces']
        # The checkbox controls visibility for this launch. Keep the renamed tab in
        # the session unless a visible workspace has since claimed its name or ID.
        hidden = self.hidden_chat
        if hidden and not any(s['name'].casefold() == hidden['workspace'].casefold()
                              or s['id'].casefold() == hidden['id'].casefold()
                              or s.get('url') == CHAT_URL for s in config.workspaces):
            workspaces = [*workspaces, hidden]
        if workspaces != self.disk_config.raw['workspaces']:
            saved['workspaces'] = deepcopy(workspaces)
            saved['catalogHash'] = sha256(self.catalog_bytes).hexdigest()
        return {
            **saved,
            'preferences': overrides,
            'activeWorkspaceId': config.settings['activeWorkspaceId'],
            'maximized': {space['id']: space['maximized'] for space in config.workspaces},
        }

    def session_identity(self, config):
        return {'version': 1, 'layout': config.path.name if self.team_session else str(config.path),
                'layoutHash': sha256(config.source.encode('utf-8')).hexdigest()}

    def read_session_bytes(self):
        try:
            return self.session_path.read_bytes()
        except FileNotFoundError:
            return None

    def restore_session(self, allow_missing_workspaces):
        config = self.disk_config
        try:
            content = self.session_bytes
            if content is None and self.legacy_session:
                content = self.legacy_session.read_bytes()
            if content is None:
                return config
            record = json.loads(content.decode('utf-8'))
        except (OSError, ValueError):
            return config
        identity = self.session_identity(config)
        if not isinstance(record, dict) or any(
            record.get(key) != value for key, value in identity.items() if key != 'layoutHash'
        ):
            return config
        raw = deepcopy(config.raw)
        preferences = record.get('preferences')
        if isinstance(preferences, dict):
            for key in PREFERENCE_KEYS.intersection(preferences):
                raw.setdefault('settings', {})[key] = preferences[key]
        # Never replay old placements against a regenerated team or catalog.
        same_layout = record.get('layoutHash') == identity['layoutHash']
        catalog_hash = sha256(self.catalog_bytes).hexdigest()
        if same_layout and record.get('catalogHash', catalog_hash) == catalog_hash:
            proposal = deepcopy(raw)
            if 'workspaces' in record:
                proposal['workspaces'] = record['workspaces']
                proposal['activeWorkspace'] = record.get('activeWorkspaceId')
            if proposal != raw:
                try:
                    restored = rebuild_layout(config, proposal, allow_missing_workspaces=allow_missing_workspaces)
                    validate_profile(self.root, restored)
                except (ValueError, TypeError, KeyError, OSError):
                    # A malformed snapshot must not block opening the base profile.
                    pass
                else:
                    if 'workspaces' in record:
                        return restored
                    raw = proposal
        active = record.get('activeWorkspaceId') if same_layout else None
        if active != config.settings['activeWorkspaceId'] and any(space['id'] == active for space in config.workspaces):
            raw['activeWorkspace'] = active
        maximized = record.get('maximized') if same_layout else None
        if isinstance(maximized, dict):
            for entry, workspace in zip(raw['workspaces'], config.workspaces, strict=True):
                selected = maximized.get(workspace['id'], workspace['maximized'])
                if selected != workspace['maximized'] and (
                    selected is None or isinstance(selected, str) and selected in workspace['layout']
                ):
                    entry['maximized'] = selected
        if raw == config.raw:
            return config
        try:
            return rebuild_layout(config, raw, allow_missing_workspaces=allow_missing_workspaces)
        except ValueError:
            # A broken state record must never prevent the authored profile from opening.
            return config

    def check_personal_target(self, path):
        if path == layouts_dir(self.root) / PERSONAL_DEFAULT_LAYOUT and self.personal_target() != path:
            raise LayoutConflict(f'The personal layout path changed: {path}')

    def personal_target(self):
        try:
            return personal_default_layout(self.root)
        except (OSError, ValueError) as exc:
            raise LayoutConflict(str(exc)) from exc

    def save_session(self, config, selection):
        if (selection == self.selection(config) and not self.session_path.exists()
                and not (self.legacy_session and self.legacy_session.exists())):
            return
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        record = self.session_identity(config) | selection
        text = json.dumps(record) + '\n'

        def check_current():
            self.check_disk()
            if self.read_session_bytes() != self.session_bytes:
                raise LayoutConflict('Profile state changed elsewhere. Your edits are unsaved. Reopen before saving.')

        write_text(self.session_path, text, before_replace=check_current)
        self.session_bytes = text.encode('utf-8')

    def commit(self, raw, *, validate=None):
        if raw == self.config.raw:
            return
        self.check_disk()
        candidate = rebuild_layout(self.config, raw, allow_missing_workspaces=True)
        validate_profile(self.root, candidate)
        if validate is not None:
            validate(candidate)
        # Prepare only new or renamed managed panes, after process conflict checks.
        previous = {pane['id']: pane['title'] for pane in self.config.panes}
        self.prepare_workspaces(candidate, previous)
        selection = self.selection(candidate)
        if selection != self.last_selection:
            from backend.team_workspace_names import sync_names
            previous_names = {s['id']: s['name'] for s in self.config.workspaces}
            changes = {s['id']: (previous_names[s['id']], s['name'])
                       for s in candidate.workspaces
                       if s['id'] in previous_names and previous_names[s['id']] != s['name']}
            with sync_names(self, managed_team(self.root, self.path), changes):
                self.save_session(self.disk_config, selection)
            self.last_selection = selection
        self.config = candidate
        self.revision = secrets.token_urlsafe(18)

    @staticmethod
    def prepare_workspaces(candidate, previous=None):
        """Prepare all managed panes on startup, or just new and renamed panes on edits."""
        catalog = candidate.catalog
        pending = []
        for pane in candidate.panes:
            if not catalog.templates[pane['template']].get('paneWorkspace'):
                continue
            paths = pane_workspace_paths(catalog.root, pane['title'], Path(pane['cwd']), catalog.location,
                                         pane.get("workspaceGeneration"))
            if previous is None or previous.get(pane['id']) != pane['title']:
                pending.append(paths)
            else:
                for path in paths:
                    if not check_workspace_directory(path, catalog.location):
                        raise catalog.location.error(f'working directory does not exist: {path}')
        for paths in pending:
            for path in paths:
                check_workspace_directory(path, catalog.location, create=True)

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
        original_panes = [group for space in original.values() for group in self.pane_entries(space.get('panes', []))]
        groups = {pane_id: (entry, members) for entry, members in original_panes for pane_id in members}
        declarations = {pane['id']: pane for pane in self.config.panes}
        raw['workspaces'] = []
        for space in settings['workspaces']:
            workspace_id, name, layout = space['id'], space['name'], space['layout']
            old = original.get(workspace_id)
            previous = by_id.get(workspace_id)
            if (previous is None and space.get('type') == 'web' and space.get('url') == BUILDER_URL
                    and not layout and not space.get('host') and not space.get('sidePane')):
                raw['workspaces'].append({'workspace': name, 'id': workspace_id, 'type': 'web', 'url': BUILDER_URL})
                continue
            if any(space.get(key) != (previous or {}).get(key) for key in ('type', 'host')):
                raise ValueError('Configure workspace types in the layout file')
            if space.get('url') != (previous or {}).get('url'):
                raise ValueError('Configure web addresses in the layout file')
            if space.get('type') == 'web' and layout:
                raise ValueError('A web workspace cannot contain terminal panes')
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
                edited['maximized'] = self.pane_reference(maximized) if maximized is not None else None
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
            if self.config.workspaces[index].get('type') == 'web':
                raise ValueError('A web workspace cannot contain terminal panes')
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
            if 'panes' not in space:
                continue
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
