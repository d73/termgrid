"""Reconcile a declarative AI launch file with runtime state on server start."""
import copy
import json
import os
import re
import shutil
import shlex
import uuid
from pathlib import Path

from backend.worker_setup import _write


def command_arguments(command):
    """Parse a command line without passing it through a shell."""
    if not isinstance(command, str):
        return command
    if not command.strip() or '\x00' in command:
        raise ValueError('Invalid command string')
    if os.name != 'nt':
        try:
            return shlex.split(command)
        except ValueError as exc:
            raise ValueError('Invalid command string') from exc
    import ctypes
    from ctypes import wintypes
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [wintypes.HLOCAL]
    free.restype = wintypes.HLOCAL
    count = ctypes.c_int()
    # The leading dummy executable gives all user arguments normal Windows
    # argument parsing, including a quoted executable path.
    result = split('dummy ' + command.strip(), ctypes.byref(count))
    if not result:
        raise ValueError('Invalid command string')
    try:
        return [result[i] for i in range(1, count.value)]
    finally:
        free(result)


def auto_tile(ids):
    """Match static/grid.js autoRetile for panes in reading order."""
    count = len(ids)
    if not count:
        return {}
    cols = count if count <= 3 else 2 if count == 4 else 3 if count <= 6 else 4
    rows = (count + cols - 1) // cols
    result, index = {}, 0
    for row in range(rows):
        row_count = min(cols, count - index)
        y = row * 3 if count > 16 else row * 12 // rows
        height = 3 if count > 16 else (row + 1) * 12 // rows - y
        for col in range(row_count):
            row_cols = 4 if count > 16 else row_count
            x = col * 12 // row_cols
            result[ids[index]] = {'x': x, 'y': y, 'w': (col + 1) * 12 // row_cols - x, 'h': height}
            index += 1
    return result


def expand_config(config):
    """Expand human-friendly templates and grids into the original full form."""
    if 'agents' in config:
        agents = config['agents']
        if not isinstance(agents, list) or not isinstance(config.get('launcher', {}), dict):
            raise ValueError('Invalid agents or launcher')
        launcher = {'id': 'launcher', 'title': 'cmd', 'role': 'launcher',
                    'command': ['${COMSPEC}', '/d', '/q', '/k'], 'cwd': '${WORKSPACE}',
                    'autoStart': True, 'startSupportServices': True}
        launcher.update(config.get('launcher', {}))
        default_template = {'command': ['${AGENT_LAUNCHER}', '${type}', '--label', '${title}', '--name', '${id}'],
                            'cwd': '${AGENTCHATTR}', 'ptyBridge': True, 'autoStart': True,
                            'pathPrepend': ['${USERPROFILE}/.local/bin', '${LOCALAPPDATA}/agy/bin'],
                            'env': {'AGY_CLI_DISABLE_AUTO_UPDATE': 'true'}}
        items = []
        for agent in agents:
            if not isinstance(agent, dict) or agent.get('type') not in ('claude', 'antigravity', 'codex'):
                raise ValueError('Invalid agent type')
            agent = copy.deepcopy(agent)
            ids = agent.pop('ids', None)
            if ids is None and 'id' in agent:
                ids = [agent.pop('id')]
            if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
                raise ValueError('Invalid agent ids')
            for pane_id in ids:
                item = {'template': 'default', **agent, 'id': pane_id}
                item.setdefault('title', {'claude': 'Claude', 'agy': 'Agy'}.get(pane_id, pane_id))
                if item['type'] == 'codex' and 'command' not in item:
                    item.setdefault('args', ['--', '--no-daemon', '--approve-for-me'])
                items.append(item)
        consoles = config.get('consoles')
        if consoles is None:
            shells = [launcher]
        else:
            if not isinstance(consoles, list) or any(c not in ('cmd', 'powershell') for c in consoles) or len(set(consoles)) != len(consoles):
                raise ValueError('Invalid consoles list')
            shells = []
            for shell in consoles:
                shells.append({'id': shell, 'title': 'cmd' if shell == 'cmd' else 'PowerShell',
                               'role': 'shell', 'shellType': shell, 'startupCommand': '',
                               'command': ['${COMSPEC}', '/d', '/s', '/q', '/k'] if shell == 'cmd' else ['${POWERSHELL}', '-NoExit'],
                               'cwd': '${WORKSPACE}', 'autoStart': True,
                               'startSupportServices': shell == 'cmd' and config.get('profile', 'ai') == 'ai'})
                if shell == 'cmd':
                    shells[-1].update(config.get('launcher', {}))
                    shells[-1].update(id='cmd', role='shell', shellType='cmd')
        config = {**config, 'templates': {'default': default_template}, 'panes': [*shells, *items]}
    templates = config.get('templates', {})
    if not isinstance(templates, dict):
        raise ValueError('templates must be an object')

    def template(name, stack=()):
        if not isinstance(name, str) or name in stack or name not in templates or not isinstance(templates[name], dict):
            raise ValueError(f'Invalid or circular template: {name}')
        value = copy.deepcopy(templates[name])
        parent = value.pop('extends', None)
        return {**(template(parent, stack + (name,)) if parent is not None else {}), **value}

    panes = []
    for item in config['panes']:
        if not isinstance(item, dict):
            raise ValueError('Invalid configured pane')
        item = copy.deepcopy(item)
        name = item.pop('template', None)
        base = template(name) if name is not None else {}
        ids = item.pop('ids', None)
        if ids is not None and (not isinstance(ids, list) or not ids or 'id' in item or not all(isinstance(i, str) and i for i in ids)):
            raise ValueError('Invalid pane ids')
        for pane_id in ids if ids is not None else [item.get('id')]:
            pane = {**base, **item}
            if ids is not None:
                pane['id'] = pane_id
                pane.setdefault('title', pane_id)
            kind = pane.pop('type', None)
            if kind is not None:
                pane.setdefault('role', kind)
            args = pane.pop('args', [])
            if not isinstance(args, list) or not all(isinstance(arg, str) and arg for arg in args):
                raise ValueError('Invalid template args')
            if 'command' in pane:
                pane['command'] = command_arguments(pane['command'])
            if name is not None:
                substitutions = {'${id}': pane.get('id'), '${title}': pane.get('title'), '${type}': kind}
                command = pane.get('command')
                if not isinstance(command, list) or not all(isinstance(arg, str) for arg in command):
                    raise ValueError('Invalid template command')
                pane['command'] = [substitutions.get(arg, arg) for arg in command] + args
            elif args:
                raise ValueError('args requires a template')
            panes.append(pane)
            if len(panes) > 32:
                raise ValueError('Too many configured panes')

    spaces = copy.deepcopy(config['workspaces'])
    for space in spaces:
        if isinstance(space, dict) and 'panes' in space:
            if 'layout' in space or 'grid' in space:
                raise ValueError('Workspace must use only one layout form')
            ids = space.pop('panes')
            if not isinstance(ids, list) or len(ids) > 32 or not all(isinstance(i, str) and i for i in ids) or len(ids) != len(set(ids)):
                raise ValueError('Invalid workspace pane list')
            space['layout'] = auto_tile(ids)
        if not isinstance(space, dict) or 'grid' not in space:
            continue
        if 'layout' in space:
            raise ValueError('Workspace cannot have both grid and layout')
        grid = space.pop('grid')
        if not isinstance(grid, list) or not grid or len(grid) > 12 or not all(isinstance(row, list) and row and len(row) <= 12 for row in grid):
            raise ValueError('Invalid workspace grid')
        layout = {}
        for y, row in enumerate(grid):
            for x, key in enumerate(row):
                if not isinstance(key, str) or not key or key in layout:
                    raise ValueError('Invalid or duplicate grid pane')
                left, right = 12 * x // len(row), 12 * (x + 1) // len(row)
                top, bottom = 12 * y // len(grid), 12 * (y + 1) // len(grid)
                layout[key] = {'x': left, 'y': top, 'w': right - left, 'h': bottom - top}
        space['layout'] = layout
    legacy = next((pane for pane in panes if pane.get('id') == 'launcher' and pane.get('role') == 'launcher'), None)
    if legacy:
        ids = {pane['id'] for pane in panes}
        candidate, number = 'cmd', 2
        while candidate in ids:
            candidate, number = f'cmd-{number}', number + 1
        legacy['id'] = candidate
        legacy['configSource'] = 'legacy-launcher'
        if legacy['command'][0] == '${COMSPEC}':
            legacy.update(role='shell', shellType='cmd', startupCommand='')
        else:
            legacy['role'] = 'custom'
        placed = False
        for space in spaces:
            if 'launcher' in space.get('layout', {}):
                space['layout'][candidate] = space['layout'].pop('launcher')
                placed = True
        if not placed:
            existing_names = {space.get('name') for space in spaces}
            name, number = 'Consoles', 2
            while name in existing_names:
                name, number = f'Consoles {number}', number + 1
            spaces.insert(0, {'name': name, 'layout': auto_tile([candidate])})
    return panes, spaces


def _agent_name(pane):
    command = pane.get('command', [])
    if '--name' not in command or command.index('--name') + 1 >= len(command):
        return None
    name = command[command.index('--name') + 1]
    return name[2:] if name.startswith('t-') else name


def apply_instance_config(path, data, root, portable=False):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    if config.get('profile') == 'generic' and 'consoles' in config and 'agents' not in config:
        config = {**config, 'agents': []}
    if (not isinstance(config.get('panes'), list) and not isinstance(config.get('agents'), list)) or not isinstance(config.get('workspaces'), list):
        raise ValueError('Invalid configured panes or workspaces')
    declared, workspaces = expand_config(config)
    agent_root = Path(os.environ.get('TERMGRID_AGENTCHATTR_DIR') or root.parent / 'agentchattr').resolve()
    agent_python = Path(os.environ.get('TERMGRID_AGENT_PYTHON') or agent_root / '.venv' / 'Scripts' / 'python.exe')
    launcher = [str(agent_python), str(agent_root / 'wrapper.py')]
    if portable:
        launcher = [str(root / '_bootstrap' / 'python.exe'), str(root / '_bootstrap' / 'wrapper_runner.py'), str(agent_root / 'wrapper.py')]
    tokens = {'${WORKSPACE}': str(root.parent), '${AGENTCHATTR}': str(agent_root),
              '${COMSPEC}': os.environ.get('COMSPEC') or str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'cmd.exe'),
              '${POWERSHELL}': shutil.which('pwsh.exe') or shutil.which('powershell.exe') or 'powershell.exe',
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
        if pane.get('configSource') == 'legacy-launcher':
            matches = [p['id'] for p in panes if p.get('configSource') == 'legacy-launcher']
            if len(matches) > 1:
                raise ValueError('Multiple saved legacy console migrations')
            if matches:
                actual_id = matches[0]
            else:
                actual_id, number = logical_id, 2
                while actual_id in existing_ids:
                    actual_id, number = f'{logical_id}-{number}', number + 1
        if actual_id is None:
            actual_id = logical_id
            if actual_id in existing_ids and not any(
                p['id'] == actual_id and (
                    (pane.get('role') == p.get('role') == 'shell' and pane.get('shellType') in ('cmd', 'powershell') and p.get('shellType') == pane.get('shellType'))
                    or (pane.get('configSource') == p.get('configSource') == 'legacy-launcher')
                ) for p in panes
            ):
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
    merged = [replacements.pop(p['id'], p) for p in panes if not (p['id'] == 'launcher' and p.get('role') == 'launcher')] + list(replacements.values())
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
    if 'consoles' in config:
        # Configured workspaces are ordered as declared; retain unrelated tabs afterwards.
        order = {spec['name']: index for index, spec in enumerate(workspaces)}
        spaces.sort(key=lambda space: order.get(space.get('name'), len(order)))
    _write(pane_file, merged)
    _write(settings_file, settings)
