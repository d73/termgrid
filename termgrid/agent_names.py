"""Update saved AI launch identities without changing pane IDs or layouts."""
import json
from pathlib import Path

from termgrid.worker_setup import _write


def remove_launch_prefixes(path):
    path = Path(path)
    panes = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(panes, list):
        raise ValueError('pane definitions must be a list')
    seen = set()
    changed = False
    for pane in panes:
        if pane.get('role') in ('shell', 'launcher'):
            continue
        command = pane.get('command', [])
        if '--name' not in command:
            continue
        index = command.index('--name') + 1
        if index >= len(command) or not isinstance(command[index], str):
            raise ValueError('invalid agent name')
        old = command[index]
        new = old[2:] if old.startswith('t-') else old
        if not new or new.casefold() in seen:
            raise ValueError(f'agent name would be empty or duplicated: {new}')
        seen.add(new.casefold())
        if new != old:
            command[index] = new
            if '--label' in command:
                label_index = command.index('--label') + 1
                if label_index < len(command) and command[label_index] == old:
                    command[label_index] = new
            if pane.get('title') == old:
                pane['title'] = new
            changed = True
    if changed:
        _write(path, panes)
