"""One-time, opt-in setup for the AI launcher's eight worker layout."""
import copy
import json
import os
import re
import tempfile
import uuid
from pathlib import Path


def _write(path, value):
    name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            name = stream.name
            json.dump(value, stream, indent=2)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def configure_workers(data):
    data = Path(data)
    pane_path, settings_path = data / 'panes.json', data / 'settings.json'
    panes = json.loads(pane_path.read_text(encoding='utf-8'))
    settings = json.loads(settings_path.read_text(encoding='utf-8')) if settings_path.exists() else {'version': 1, 'workspaces': []}
    if not isinstance(panes, list) or not isinstance(settings, dict) or settings.get('version', 1) != 1:
        raise ValueError('Cannot configure Codex workers: invalid saved data')
    if settings.get('codexWorkersSetup') == 1:
        return
    spaces = settings.setdefault('workspaces', [])
    if not isinstance(spaces, list):
        raise ValueError('Cannot configure Codex workers: invalid workspaces')
    matching = [s for s in spaces if s.get('name') in ('Codex Workers', 'Codex Workers 1')]
    if len(matching) > 1 or any(s.get('name') == 'Codex Workers 2' for s in spaces):
        raise ValueError('Cannot configure Codex workers: worker tabs already exist')
    by_id = {p['id']: p for p in panes}
    first = matching[0] if matching else {'id': str(uuid.uuid4()), 'name': 'Codex Workers 1', 'layout': {}}
    current = list(first.get('layout', {}))
    if any(i not in by_id or by_id[i].get('role') != 'codex' for i in current) or len(current) > 4:
        raise ValueError('Cannot configure Codex workers: existing worker tab has other panes or more than four workers')
    used_elsewhere = {i for space in spaces if space is not first for i in space.get('layout', {})}
    candidates = [p for p in panes if p.get('role') == 'codex' and p['id'] not in current and p['id'] not in used_elsewhere]
    current.extend(p['id'] for p in candidates[:8-len(current)])
    templates = [p for p in panes if p.get('role') == 'codex']
    if not templates:
        raise ValueError('Cannot configure Codex workers: no Codex pane template')
    template_command = templates[0].get('command', [])
    if '--name' not in template_command or template_command.index('--name') + 1 >= len(template_command):
        raise ValueError('Cannot configure Codex workers: template has no agent name')
    existing_name = template_command[template_command.index('--name') + 1]
    stem = (re.sub(r'\d+$', '', existing_name) if re.search(r'\d+$', existing_name) else existing_name + '-')[:32] or 'codex-'
    names = set()
    for pane in panes:
        command = pane.get('command', [])
        if '--name' in command and command.index('--name') + 1 < len(command):
            names.add(command[command.index('--name') + 1])
    number = 1
    while len(current) < 8:
        while f'{stem}{number}' in names or f'worker-{stem}{number}' in by_id:
            number += 1
        name, pane_id = f'{stem}{number}', f'worker-{stem}{number}'
        pane = copy.deepcopy(templates[0])
        pane.update(id=pane_id, title=name, autoStart=True)
        command = pane['command']
        if '--name' not in command:
            raise ValueError('Cannot configure Codex workers: template has no agent name')
        command[command.index('--name') + 1] = name
        if '--label' in command:
            command[command.index('--label') + 1] = name
        panes.append(pane)
        by_id[pane_id] = pane
        names.add(name)
        current.append(pane_id)
    if len(panes) > 32:
        raise ValueError('Cannot configure Codex workers: pane limit exceeded')
    for pane_id in current:
        by_id[pane_id]['autoStart'] = True
    if not spaces:
        orchestrators = [p['id'] for p in panes if p.get('role') in ('claude', 'antigravity')]
        spaces.append({'id': str(uuid.uuid4()), 'name': 'Orchestrators', 'layout': {p: {'x': i * 6, 'y': 0, 'w': 6, 'h': 12} for i, p in enumerate(orchestrators[:2])}})
    first['name'] = 'Codex Workers 1'
    first['layout'] = {p: {'x': (i % 2) * 6, 'y': (i // 2) * 6, 'w': 6, 'h': 6} for i, p in enumerate(current[:4])}
    first['maximized'] = None
    if not matching:
        spaces.append(first)
    spaces.append({'id': str(uuid.uuid4()), 'name': 'Codex Workers 2', 'layout': {p: {'x': (i % 2) * 6, 'y': (i // 2) * 6, 'w': 6, 'h': 6} for i, p in enumerate(current[4:])}, 'maximized': None})
    settings['codexWorkersSetup'] = 1
    # Write panes first; a retry can discover them if settings writing fails.
    _write(pane_path, panes)
    _write(settings_path, settings)
