"""Reconcile a declarative AI launch file with runtime state on server start."""
import copy
import json
import os
import re
import uuid
from pathlib import Path

from backend.worker_setup import _write


def _agent_name(pane):
    command = pane.get('command', [])
    if '--name' not in command or command.index('--name') + 1 >= len(command):
        return None
    name = command[command.index('--name') + 1]
    return name[2:] if name.startswith('t-') else name


def apply_instance_config(path, data, root, portable=False):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    declared = config['panes']
    workspaces = config['workspaces']
    if not isinstance(declared, list) or not isinstance(workspaces, list) or len(declared) > 32:
        raise ValueError('Invalid configured panes or workspaces')
    agent_root = Path(os.environ.get('TERMGRID_AGENTCHATTR_DIR') or root.parent / 'agentchattr').resolve()
    agent_python = Path(os.environ.get('TERMGRID_AGENT_PYTHON') or agent_root / '.venv' / 'Scripts' / 'python.exe')
    launcher = [str(agent_python), str(agent_root / 'wrapper.py')]
    if portable:
        launcher = [str(root / '_bootstrap' / 'python.exe'), str(root / '_bootstrap' / 'wrapper_runner.py'), str(agent_root / 'wrapper.py')]
    tokens = {'${WORKSPACE}': str(root.parent), '${AGENTCHATTR}': str(agent_root),
              '${COMSPEC}': os.environ.get('COMSPEC') or str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'cmd.exe'),
              '${USERPROFILE}': os.environ.get('USERPROFILE') or str(Path.home()),
              '${LOCALAPPDATA}': os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')}

    def resolve(value):
        if not isinstance(value, str) or not value:
            raise ValueError('Empty or invalid configured path')
        for token, replacement in tokens.items():
            if value.startswith(token):
                return os.path.normpath(replacement + value[len(token):])
        if '${' in value:
            raise ValueError(f'Unknown path token: {value}')
        return value

    pane_file, settings_file = data / 'panes.json', data / 'settings.json'
    panes = json.loads(pane_file.read_text(encoding='utf-8'))
    settings = json.loads(settings_file.read_text(encoding='utf-8')) if settings_file.exists() else {'version': 1, 'workspaces': []}
    if not isinstance(panes, list) or not isinstance(settings, dict) or settings.get('version', 1) != 1 or not isinstance(settings.get('workspaces', []), list):
        raise ValueError('Invalid saved panes or settings')
    existing_ids = {p['id'] for p in panes}
    by_identity = {}
    for pane in panes:
        name = _agent_name(pane)
        if name:
            key = (pane.get('role'), name.casefold())
            if key in by_identity:
                raise ValueError(f'Duplicate saved agent identity: {name}')
            by_identity[key] = pane['id']
    id_map, replacements, identities = {}, {}, set()
    for item in declared:
        if not isinstance(item, dict) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}', item.get('id', '')):
            raise ValueError('Invalid configured pane id')
        logical_id = item['id']
        if logical_id in id_map:
            raise ValueError(f'Duplicate configured pane: {logical_id}')
        pane = copy.deepcopy(item)
        command = pane.get('command')
        if not isinstance(command, list) or not command or not all(isinstance(arg, str) and arg for arg in command):
            raise ValueError(f'Invalid command for {logical_id}')
        name = _agent_name(pane)
        if name:
            if name.casefold() in identities:
                raise ValueError(f'Duplicate configured agent identity: {name}')
            identities.add(name.casefold())
        actual_id = by_identity.get((pane.get('role'), name.casefold())) if name else None
        if actual_id is None:
            actual_id = logical_id
            if actual_id in existing_ids and not any(p['id'] == actual_id and p.get('role') == pane.get('role') and pane.get('role') == 'launcher' for p in panes):
                raise ValueError(f'Configured pane id conflicts with a saved pane: {actual_id}')
        if actual_id in replacements:
            raise ValueError(f'Multiple configured panes map to {actual_id}')
        id_map[logical_id] = actual_id
        pane['id'] = actual_id
        pane['command'] = [expanded for arg in command for expanded in (launcher if arg == '${AGENT_LAUNCHER}' else [resolve(arg)])]
        pane['cwd'] = resolve(pane.get('cwd'))
        if 'pathPrepend' in pane:
            if not isinstance(pane['pathPrepend'], list):
                raise ValueError('pathPrepend must be a list')
            pane['pathPrepend'] = [resolve(value) for value in pane['pathPrepend']]
        replacements[actual_id] = pane
    merged = [replacements.pop(p['id'], p) for p in panes] + list(replacements.values())
    from backend.service import validate_panes
    if portable:
        from backend.default_panes import resolve_portable_panes
        validate_panes(resolve_portable_panes(copy.deepcopy(merged), root))
    else:
        validate_panes(merged)
    spaces = settings.setdefault('workspaces', [])
    declared_names = set()
    for spec in workspaces:
        if not isinstance(spec, dict) or not isinstance(spec.get('name'), str) or not spec['name'].strip() or not isinstance(spec.get('layout'), dict):
            raise ValueError('Invalid configured workspace')
        name = spec['name']
        if name in declared_names:
            raise ValueError(f'Duplicate configured workspace: {name}')
        declared_names.add(name)
        matches = [s for s in spaces if s.get('name') == name or (name == 'Codex Workers 1' and s.get('name') == 'Codex Workers')]
        if len(matches) > 1:
            raise ValueError(f'Ambiguous existing workspace: {name}')
        space = matches[0] if matches else {'id': str(uuid.uuid4()), 'name': name, 'layout': {}}
        layout = {}
        for key, rect in spec['layout'].items():
            if key not in id_map or not isinstance(rect, dict) or set(rect) != {'x', 'y', 'w', 'h'} or any(type(rect[n]) is not int for n in rect):
                raise ValueError(f'Invalid layout for {key}')
            if rect['x'] < 0 or rect['y'] < 0 or rect['w'] <= 0 or rect['h'] <= 0 or rect['x'] + rect['w'] > 12:
                raise ValueError(f'Out-of-bounds layout for {key}')
            layout[id_map[key]] = rect
        extras = {key: rect for key, rect in space.get('layout', {}).items() if key not in id_map.values()}
        if extras:
            spaces.append({'id': str(uuid.uuid4()), 'name': f'{name} (preserved)', 'layout': extras})
        space.update(name=name, layout=layout, maximized=None)
        if not matches:
            spaces.append(space)
    settings.pop('codexWorkersSetup', None)
    _write(pane_file, merged)
    _write(settings_file, settings)
