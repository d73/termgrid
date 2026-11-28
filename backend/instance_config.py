"""Reconcile a declarative AI launch file with runtime state on server start."""
import copy
import json
import os
import re
import shutil
import shlex
import uuid
from pathlib import Path

from backend.state_io import write_state
from backend.config_defaults import load_defaults
from backend.panes import AGENT_ROLES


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
    config = copy.deepcopy(config)
    if 'panes' in config:
        defaults = load_defaults()
        templates = config.get('pane_templates', {})
        if not isinstance(templates, dict):
            raise ValueError('pane_templates must be an object')

        def normalize(spec, template_name=None):
            if not isinstance(spec, dict):
                raise ValueError('Invalid pane template or pane')
            spec = copy.deepcopy(spec)
            shell = spec.pop('shell', None)
            if shell is not None:
                if shell not in defaults['shells']:
                    raise ValueError(f'Unknown shell: {shell}')
                selected = defaults['shells'][shell]
                spec = {'title': 'cmd' if shell == 'cmd' else 'PowerShell',
                        'role': 'shell', 'shellType': shell, 'startupCommand': '',
                        'executable': selected['executable'], 'args': selected['args'],
                        'configuredShell': True, **spec}
            installed = spec.pop('installed_agent', None)
            if installed is not None:
                if installed not in defaults['installed_agents']:
                    raise ValueError(f'Unknown installed agent: {installed}')
                agent = defaults['installed_agents'][installed]
                spec.setdefault('executable', agent['executable'])
                spec.setdefault('args', copy.deepcopy(agent.get('args', [])))
            if 'executable' in spec:
                if 'command' in spec:
                    raise ValueError('Use executable or command, not both')
                spec['command'] = [spec.pop('executable')]
            spec.setdefault('cwd', '${WORKSPACE}')
            spec.setdefault('autoStart', True)
            spec.setdefault('ptyBridge', False)
            spec.setdefault('role', template_name if template_name in ('claude', 'antigravity', 'codex') else 'custom')
            if spec['role'] != 'shell':
                spec['deferMissingCwd'] = True
            return spec

        normalized_templates = {name: normalize(value, name) for name, value in templates.items()}
        normalized_panes = []
        for item in config['panes']:
            if not isinstance(item, dict):
                raise ValueError('Invalid configured pane')
            if 'template' in item:
                normalized_panes.append(item)
            else:
                normalized_panes.append(normalize(item))
        config = {**config, 'templates': normalized_templates, 'panes': normalized_panes}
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
            pane.setdefault('title', pane.get('id'))
            if 'executable' in pane:
                pane['command'] = [pane.pop('executable')]
            kind = pane.pop('type', None)
            if kind is not None:
                pane.setdefault('role', kind)
            args = pane.pop('args', [])
            if isinstance(args, str):
                args = command_arguments(args) if args.strip() else []
            if not isinstance(args, list) or not all(isinstance(arg, str) and arg for arg in args):
                raise ValueError('Invalid template args')
            if 'command' in pane:
                pane['command'] = command_arguments(pane['command'])
            if name is not None or 'command' in pane:
                substitutions = {'${id}': pane.get('id'), '${title}': pane.get('title'), '${type}': kind}
                command = pane.get('command')
                if not isinstance(command, list) or not all(isinstance(arg, str) for arg in command):
                    raise ValueError('Invalid template command')
                def substitute(arg):
                    for key, replacement in substitutions.items():
                        if replacement is not None:
                            arg = arg.replace(key, replacement)
                    return arg
                pane['command'] = [substitute(arg) for arg in [*command, *args]]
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
    return panes, spaces


def apply_instance_config(path, data, root, portable=False):
    config = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(config, dict) or not isinstance(config.get('panes'), list) or not isinstance(config.get('workspaces'), list):
        raise ValueError('Invalid configured panes or workspaces')
    declared, workspaces = expand_config(config)
    agent_root = Path(os.environ.get('TERMGRID_AGENTCHATTR_DIR') or root.parent / 'agentchattr').resolve()
    tokens = {'${APP}': str(root), '${WORKSPACE}': str(root.parent), '${AGENTCHATTR}': str(agent_root),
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
    saved_panes = {pane['id']: pane for pane in panes}
    id_map, replacements = {}, {}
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
        actual_id = logical_id
        if actual_id in replacements:
            raise ValueError(f'Multiple configured panes map to {actual_id}')
        id_map[logical_id] = actual_id
        pane['id'] = actual_id
        pane['command'] = [resolve(arg) for arg in command]
        if portable and len(pane['command']) > 1 and pane['command'][1] == str(agent_root / 'wrapper.py'):
            expected_python = str(agent_root / '.venv' / 'Scripts' / 'python.exe')
            if os.path.normcase(pane['command'][0]) == os.path.normcase(expected_python):
                pane['command'] = [str(root / '_bootstrap' / 'python.exe'), str(root / '_bootstrap' / 'wrapper_runner.py'), *pane['command'][1:]]
        pane['cwd'] = resolve(pane.get('cwd'))
        if 'pathPrepend' in pane:
            if not isinstance(pane['pathPrepend'], list):
                raise ValueError('pathPrepend must be a list')
            pane['pathPrepend'] = [resolve(value) for value in pane['pathPrepend']]
        saved = saved_panes.get(actual_id, {})
        if pane.get('role') in AGENT_ROLES and pane['role'] == saved.get('role') and 'agentOverrides' in saved:
            overrides = saved['agentOverrides']
            if isinstance(overrides, dict):
                overrides = {key: value for key, value in overrides.items() if key != 'cwd'}
            if overrides != {}:
                pane['agentOverrides'] = overrides
        replacements[actual_id] = pane
    spaces = settings.setdefault('workspaces', [])
    if spaces and all(isinstance(space, dict) and isinstance(space.get('layout'), dict) for space in spaces):
        placed_ids = {pane_id for space in spaces for pane_id in space['layout']}
        # Closing a UI-added agent removes its tile, but older versions leave its definition behind.
        panes = [pane for pane in panes if not (
            pane['id'].startswith('agent-') and pane.get('role') in AGENT_ROLES
            and pane['id'] not in placed_ids and pane['id'] not in replacements
        )]
    merged = [replacements.pop(p['id'], p) for p in panes] + list(replacements.values())
    from backend.service import validate_panes
    if portable:
        from backend.default_panes import resolve_portable_panes
        validate_panes(resolve_portable_panes(copy.deepcopy(merged), root))
    else:
        validate_panes(merged)
    declared_names = set()
    replaced_names = set()
    for spec in workspaces:
        if not isinstance(spec, dict) or not isinstance(spec.get('name'), str) or not spec['name'].strip() or not isinstance(spec.get('layout'), dict):
            raise ValueError('Invalid configured workspace')
        name = spec['name']
        if name in declared_names:
            raise ValueError(f'Duplicate configured workspace: {name}')
        declared_names.add(name)
        replaces = spec.get('replaces', [])
        if not isinstance(replaces, list) or not all(isinstance(old, str) and old.strip() for old in replaces):
            raise ValueError(f'Invalid replaced workspace names for {name}')
        for old in replaces:
            if old in replaced_names:
                raise ValueError(f'Workspace replaced more than once: {old}')
            replaced_names.add(old)
        matches = []
        for saved_name in [name, *replaces]:
            saved = [s for s in spaces if s.get('name') == saved_name]
            if len(saved) > 1:
                raise ValueError(f'Ambiguous existing workspace: {saved_name}')
            matches.extend(saved)
        space = matches[0] if matches else {'id': str(uuid.uuid4()), 'name': name, 'layout': {}}
        layout = {}
        for key, rect in spec['layout'].items():
            if key not in id_map or not isinstance(rect, dict) or set(rect) != {'x', 'y', 'w', 'h'} or any(type(rect[n]) is not int for n in rect):
                raise ValueError(f'Invalid layout for {key}')
            if rect['x'] < 0 or rect['y'] < 0 or rect['w'] <= 0 or rect['h'] <= 0 or rect['x'] + rect['w'] > 12:
                raise ValueError(f'Out-of-bounds layout for {key}')
            layout[id_map[key]] = rect
        for saved in matches:
            extras = {key: rect for key, rect in saved.get('layout', {}).items() if key not in id_map.values()}
            if extras:
                spaces.append({'id': str(uuid.uuid4()), 'name': f"{saved['name']} (preserved)", 'layout': extras})
        for retired in matches[1:]:
            spaces.remove(retired)
            if settings.get('activeWorkspaceId') == retired['id']:
                settings['activeWorkspaceId'] = space['id']
        space.update(name=name, layout=layout, maximized=None)
        if not matches:
            spaces.append(space)
    if declared_names & replaced_names:
        raise ValueError('A configured workspace cannot also be replaced')
    # Configured workspaces are ordered as declared; retain unrelated tabs afterwards.
    order = {spec['name']: index for index, spec in enumerate(workspaces)}
    spaces.sort(key=lambda space: order.get(space.get('name'), len(order)))
    write_state(pane_file, merged)
    write_state(settings_file, settings)
    return tuple(id_map.values())
