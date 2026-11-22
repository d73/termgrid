// Workspace UI; the transport is deliberately mocked until the server contract is settled.
import { MockTransport } from './mock.js';
import { ServerTransport } from './transport.js';
import { DragBuffer } from './drag-buffer.js';
import { place, preset } from './grid.js';

const mockMode = new URLSearchParams(location.search).get('mock') === '1';
const transport = mockMode ? new MockTransport() : new ServerTransport(showNotice);
const grid = document.querySelector('.grid');
const tabs = document.querySelector('.tabs');
const dialog = document.querySelector('.dialog');
const notice = document.querySelector('.notice');
const terminals = new Map();
const tiles = new Map();
let state;
let selected = 0;
let launcherSelected = false;
let saveTimer;
let dragging = null;
let noticeTimer;

const icons = {
  launcher: 'M3 5h18v14H3z M6 9l3 3-3 3 M11 16h5',
  claude: 'M12 3v18 M3 12h18 M5.6 5.6l12.8 12.8 M18.4 5.6L5.6 18.4',
  agy: 'M12 3l2.6 5.4L20 11l-5.4 2.6L12 19l-2.6-5.4L4 11l5.4-2.6z',
  codex: 'M8 6l-5 6 5 6 M16 6l5 6-5 6 M14 4l-4 16',
  custom: 'M4 5h16v14H4z M7 9l3 3-3 3 M12 16h4',
  maximize: 'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5',
  restart: 'M20 7v5h-5 M19 12a7 7 0 1 1-2-5',
  start: 'M7 4l12 8-12 8z',
  copy: 'M8 8h12v12H8z M4 16V4h12',
  close: 'M5 5l14 14 M19 5L5 19',
  check: 'M4 12l5 5L20 6',
};
function svgIcon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', icons[name]);
  svg.append(path);
  return svg;
}

function setHealth(label, disconnected = false) {
  const health = document.querySelector('.health');
  health.dataset.tooltip = label;
  health.setAttribute('aria-label', label);
  health.dataset.status = disconnected ? 'disconnected' : 'connected';
}

function showNotice(message) {
  clearTimeout(noticeTimer);
  notice.querySelector('.notice-text').textContent = message;
  notice.hidden = false;
  const fatal = /\(E_(CONNECTION|TERMINAL_CONNECTION|BOOTSTRAP)\)/.test(message);
  if (/\(E_(CONNECTION|BOOTSTRAP)\)/.test(message)) setHealth('Disconnected', true);
  if (!fatal) noticeTimer = setTimeout(() => { notice.hidden = true; }, 5000);
}
notice.querySelector('.notice-close').addEventListener('click', () => { clearTimeout(noticeTimer); notice.hidden = true; });

function button(label, glyph, action, destructive = false) {
  const item = document.createElement('button');
  item.type = 'button';
  item.className = 'icon-button';
  item.append(svgIcon(glyph));
  item.setAttribute('aria-label', label);
  item.dataset.tooltip = label;
  if (destructive) item.dataset.danger = '';
  item.addEventListener('click', event => { event.stopPropagation(); action(item); });
  return item;
}

function workspace() { return state.settings.workspaces[selected]; }
function selectWorkspace(index) {
  launcherSelected = false;
  selected = index;
  state.settings.activeWorkspaceId = workspace().id;
  scheduleSave();
  render();
}
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    try { await transport.saveSettings(state.settings); }
    catch { showNotice('Settings could not be saved. Retry the change. (E_SETTINGS_SAVE)'); }
  }, 300);
}

function applyTheme(mode) {
  state.settings.theme = mode;
  const light = mode === 'light' || (mode === 'system' && matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.dataset.theme = light ? 'day' : 'night';
  try { localStorage.setItem('termgrid-theme', mode); } catch { /* storage is optional */ }
  scheduleSave();
}

function updateTabs() {
  tabs.replaceChildren();
  const launcherTab = document.createElement('button');
  launcherTab.className = 'launcher-tab tab';
  launcherTab.type = 'button';
  launcherTab.append(svgIcon('launcher'), document.createTextNode('Launcher'));
  launcherTab.setAttribute('aria-selected', String(launcherSelected));
  launcherTab.addEventListener('click', () => { launcherSelected = true; render(); });
  tabs.append(launcherTab);
  state.settings.workspaces.forEach((space, index) => {
    const tab = document.createElement('button');
    tab.className = 'tab';
    tab.type = 'button';
    tab.draggable = true;
    const paneIds = Object.keys(space.layout);
    const paneStates = paneIds.map(id => state.panes.find(p => p.id === id)?.status);
    const dot = document.createElement('span');
    dot.className = 'tab-status';
    dot.dataset.status = !paneIds.length ? 'empty' : paneStates.every(status => status === 'running') ? 'running' : 'attention';
    dot.setAttribute('aria-hidden', 'true');
    tab.append(dot, document.createTextNode(space.name));
    tab.setAttribute('aria-selected', String(!launcherSelected && index === selected));
    tab.addEventListener('click', () => selectWorkspace(index));
    tab.addEventListener('dragstart', event => {
      event.dataTransfer.setData('application/x-termgrid-tab', String(index));
      event.dataTransfer.effectAllowed = 'move';
    });
    tab.addEventListener('keydown', event => {
      if (!event.altKey || !event.shiftKey || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      const target = index + (event.key === 'ArrowLeft' ? -1 : 1);
      if (target < 0 || target >= state.settings.workspaces.length) return;
      event.preventDefault();
      const active = workspace();
      const [moved] = state.settings.workspaces.splice(index, 1);
      state.settings.workspaces.splice(target, 0, moved);
      selected = state.settings.workspaces.indexOf(active);
      scheduleSave();
      render();
      tabs.children[target + 1].focus();
    });
    tab.addEventListener('dragover', event => { event.preventDefault(); tab.classList.add('drop-target'); });
    tab.addEventListener('dragleave', () => tab.classList.remove('drop-target'));
    tab.addEventListener('drop', event => {
      event.preventDefault();
      tab.classList.remove('drop-target');
      const fromTab = event.dataTransfer.getData('application/x-termgrid-tab');
      if (fromTab !== '') {
        const from = Number(fromTab);
        if (!Number.isInteger(from) || from < 0 || from >= state.settings.workspaces.length || from === index) return;
        const active = workspace();
        const [moved] = state.settings.workspaces.splice(from, 1);
        state.settings.workspaces.splice(index, 0, moved);
        selected = state.settings.workspaces.indexOf(active);
        scheduleSave();
        render();
        return;
      }
      const id = event.dataTransfer.getData('text/plain');
      if (!id || !workspace().layout[id] || index === selected) return;
      delete workspace().layout[id];
      space.layout = place(space.layout, id, { x: 0, y: 0, w: 6, h: 8 });
      scheduleSave();
      render();
    });
    tabs.append(tab);
  });
}

function renderPositions() {
  for (const tile of grid.querySelectorAll('.tile')) {
    const rect = workspace().layout[tile.dataset.pane];
    if (!rect) continue;
    tile.style.gridColumn = `${rect.x + 1} / span ${rect.w}`;
    tile.style.gridRow = `${rect.y + 1} / span ${rect.h}`;
  }
}

function fitAll() {
  if (dragging) return;
  for (const [id, entry] of terminals) {
    if ((id === 'launcher') !== launcherSelected) continue;
    if (id !== 'launcher' && !workspace().layout[id]) continue;
    try {
      entry.fit.fit();
      if (entry.owner) entry.socket.send(JSON.stringify({ resize: [entry.term.cols, entry.term.rows] }));
    } catch { /* hidden or not yet measurable */ }
  }
}

function setupTerminal(pane, element) {
  const term = new Terminal({ theme: { background: '#111622', foreground: '#e2e8f0', cursor: '#e2e8f0' }, fontFamily: 'Consolas, monospace', fontSize: state.settings.fontSize || 14,
    scrollback: state.settings.scrollback || 5000, cursorBlink: true });
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(element);
  try {
    const webgl = new WebglAddon.WebglAddon();
    webgl.onContextLoss(() => webgl.dispose());
    term.loadAddon(webgl);
  } catch { /* xterm DOM renderer remains available */ }
  const entry = { term, fit, socket: null, pending: new DragBuffer(), owner: mockMode, generation: 0 };
  const reflectOwnership = owner => {
    entry.owner = owner;
    term.options.disableStdin = !owner;
    const badge = tiles.get(pane.id)?.querySelector('.read-only');
    if (badge) badge.hidden = owner;
    if (owner) requestAnimationFrame(fitAll);
  };
  reflectOwnership(mockMode);
  entry.stop = () => {
    entry.generation += 1;
    entry.socket?.close();
    reflectOwnership(false);
  };
  entry.reconnect = () => {
    const generation = ++entry.generation;
    entry.socket = transport.connect(pane.id, data => {
      if (generation !== entry.generation) return;
      if (dragging === pane.id) {
        if (!entry.pending.push(data)) entry.stop();
      } else term.write(data);
    }, () => {
      if (generation !== entry.generation) return;
      term.reset();
      reflectOwnership(mockMode);
      if (document.activeElement === term.textarea) entry.socket.send(JSON.stringify({ focus: true }));
      requestAnimationFrame(fitAll);
    }, code => {
      if (generation !== entry.generation) return;
      pane.status = 'exited';
      updateTabs();
      const status = tiles.get(pane.id)?.querySelector('.tile-status');
      if (status) {
        status.dataset.status = 'exited';
        status.setAttribute('aria-label', 'exited');
        status.title = 'exited';
      }
      term.write(`\r\n\x1b[33mProcess exited (code ${Number(code)}). Use Restart in the header.\x1b[0m\r\n`);
    }, owner => { if (generation === entry.generation) reflectOwnership(owner); });
  };
  if (pane.status === 'running') entry.reconnect();
  else entry.socket = { send() {}, close() {} };
  if (pane.status !== 'running') term.write('Pane is not running. Use Start in the header.');
  term.textarea.addEventListener('focus', () => entry.socket.send(JSON.stringify({ focus: true })));
  term.onData(data => { if (entry.owner) entry.socket.send(new TextEncoder().encode(data)); });
  terminals.set(pane.id, entry);
}

function flush(id) {
  const entry = terminals.get(id);
  if (!entry) return;
  const pending = entry.pending.take();
  if (pending.overflow) entry.reconnect();
  else for (const frame of pending.frames) entry.term.write(frame);
}

function confirmAction(title, message, action) {
  dialog.querySelector('.dialog-title').textContent = title;
  dialog.querySelector('.dialog-body').textContent = message;
  dialog.returnValue = '';
  dialog.addEventListener('close', async function onClose() {
    if (dialog.returnValue === 'confirm') {
      try { await action(); }
      catch (error) { showNotice(error.message || 'Action failed. Try again. (E_ACTION)'); }
    }
  }, { once: true });
  dialog.showModal();
}

function choose(title, choices, action) {
  dialog.querySelector('.dialog-title').textContent = title;
  const body = dialog.querySelector('.dialog-body');
  body.replaceChildren();
  const select = document.createElement('select');
  select.setAttribute('aria-label', title);
  for (const [value, label] of choices) {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = label;
    select.append(option);
  }
  body.append(select);
  dialog.returnValue = '';
  dialog.addEventListener('close', async () => {
    if (dialog.returnValue === 'confirm') {
      try { await action(select.value); }
      catch (error) { showNotice(error.message || 'Action failed. Try again. (E_ACTION)'); }
    }
  }, { once: true });
  dialog.showModal();
}

function promptName(title, initial, action) {
  dialog.querySelector('.dialog-title').textContent = title;
  const body = dialog.querySelector('.dialog-body');
  body.replaceChildren();
  const input = document.createElement('input');
  input.setAttribute('aria-label', title);
  input.value = initial;
  input.maxLength = 40;
  body.append(input);
  dialog.returnValue = '';
  dialog.addEventListener('close', () => {
    if (dialog.returnValue === 'confirm' && input.value.trim()) action(input.value.trim());
  }, { once: true });
  dialog.showModal();
}

function promptNumber(title, initial, minimum, maximum, action) {
  dialog.querySelector('.dialog-title').textContent = title;
  const body = dialog.querySelector('.dialog-body');
  body.replaceChildren();
  const input = document.createElement('input');
  input.type = 'number';
  input.min = String(minimum);
  input.max = String(maximum);
  input.value = String(initial);
  input.setAttribute('aria-label', title);
  body.append(input);
  dialog.returnValue = '';
  dialog.addEventListener('close', () => {
    if (dialog.returnValue !== 'confirm') return;
    const value = Number(input.value);
    if (!Number.isInteger(value) || value < minimum || value > maximum) {
      showNotice(`Enter a whole number from ${minimum} to ${maximum}.`);
      return;
    }
    action(value);
  }, { once: true });
  dialog.showModal();
}

function changeRect(id, next) {
  workspace().layout = place(workspace().layout, id, next);
  renderPositions();
  scheduleSave();
  requestAnimationFrame(fitAll);
}

function toggleMaximize(id) {
  workspace().maximized = workspace().maximized === id ? null : id;
  for (const tile of grid.querySelectorAll('.tile')) {
    tile.classList.toggle('maximized', tile.dataset.pane === workspace().maximized);
  }
  scheduleSave();
  requestAnimationFrame(fitAll);
}

async function paneAction(pane, action) {
  const result = await transport.action(pane.id, action);
  if (result?.pane) Object.assign(pane, result.pane);
  const entry = terminals.get(pane.id);
  if (entry) { entry.stop(); entry.term.dispose(); terminals.delete(pane.id); }
  tiles.get(pane.id)?.remove();
  tiles.delete(pane.id);
  if (action === 'stop') delete workspace().layout[pane.id];
  scheduleSave();
  render();
}

function pointerResize(event, id, direction) {
  event.preventDefault();
  event.stopPropagation();
  const origin = { ...workspace().layout[id] };
  const width = (grid.clientWidth - 20 + 8) / 12;
  const startX = event.clientX;
  const startY = event.clientY;
  dragging = id;
  const move = moveEvent => {
    const dx = Math.round((moveEvent.clientX - startX) / width);
    const style = getComputedStyle(grid);
    const dy = Math.round((moveEvent.clientY - startY) / (parseFloat(style.gridAutoRows) + parseFloat(style.rowGap)));
    const next = { ...origin };
    if (direction.includes('e')) next.w += dx;
    if (direction.includes('s')) next.h += dy;
    if (direction.includes('w')) { next.x += dx; next.w -= dx; }
    if (direction.includes('n')) { next.y += dy; next.h -= dy; }
    changeRect(id, next);
  };
  const done = () => {
    window.removeEventListener('pointermove', move);
    dragging = null;
    flush(id);
    fitAll();
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', done, { once: true });
}

function tileFor(pane) {
  const tile = document.createElement('section');
  tile.className = 'tile';
  tile.dataset.pane = pane.id;
  const head = document.createElement('header');
  head.className = 'tile-head';
  head.tabIndex = 0;
  head.draggable = true;
  head.setAttribute('aria-label', `${pane.title}: Alt and arrow keys move; Alt Shift and arrow keys resize`);
  const icon = document.createElement('span'); icon.className = 'role-icon';
  icon.dataset.role = /^claude/i.test(pane.id) ? 'claude' : /^agy/i.test(pane.id) ? 'agy' : /^codex/i.test(pane.id) ? 'codex' : 'custom';
  icon.append(svgIcon(icon.dataset.role)); icon.setAttribute('aria-hidden', 'true');
  const title = document.createElement('span'); title.className = 'tile-title'; title.textContent = pane.title;
  const readOnly = document.createElement('span'); readOnly.className = 'read-only'; readOnly.textContent = 'Read only';
  readOnly.hidden = mockMode;
  const status = document.createElement('span'); status.className = 'tile-status'; status.textContent = '●'; status.title = pane.status || 'unknown';
  status.dataset.status = pane.status || 'unknown';
  status.setAttribute('role', 'img'); status.setAttribute('aria-label', pane.status || 'unknown');
  head.append(icon, title, readOnly, status);
  head.append(button('Maximize or restore', 'maximize', () => toggleMaximize(pane.id)));
  if (pane.status === 'running') {
    head.append(button('Restart pane', 'restart', () => confirmAction('Restart pane?', `Restart ${pane.title}?`, () => paneAction(pane, 'restart'))));
  } else {
    head.append(button('Start pane', 'start', async () => {
      try { await paneAction(pane, 'start'); }
      catch (error) { showNotice(error.message); }
    }));
  }
  head.append(button('Copy output', 'copy', async item => {
    const buffer = terminals.get(pane.id).term.buffer.active;
    const text = Array.from({ length: buffer.length }, (_, index) => buffer.getLine(index)?.translateToString(true) || '').join('\n');
    try {
      await navigator.clipboard.writeText(text);
      item.replaceChildren(svgIcon('check')); item.classList.add('copied');
      clearTimeout(item.copyTimer);
      item.copyTimer = setTimeout(() => { item.replaceChildren(svgIcon('copy')); item.classList.remove('copied'); }, 1500);
    } catch { showNotice('Could not copy output. Check clipboard access. (E_CLIPBOARD)'); }
  }));
  head.append(button('Close pane', 'close', () => confirmAction('Close pane?', `Stop ${pane.title}?`, async () => {
    await paneAction(pane, 'stop');
  }), true));
  head.addEventListener('dblclick', () => toggleMaximize(pane.id));
  head.addEventListener('dragstart', event => { dragging = pane.id; event.dataTransfer.setData('text/plain', pane.id); tile.classList.add('dragging'); });
  head.addEventListener('dragend', () => { dragging = null; tile.classList.remove('dragging'); flush(pane.id); fitAll(); });
  head.addEventListener('keydown', event => {
    if (event.key.toLowerCase() === 'f' && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      toggleMaximize(pane.id);
      return;
    }
    if (!event.altKey || !event.key.startsWith('Arrow')) return;
    event.preventDefault();
    const rect = { ...workspace().layout[pane.id] };
    const dx = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    const dy = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
    if (event.shiftKey) { rect.w += dx; rect.h += dy; } else { rect.x += dx; rect.y += dy; }
    changeRect(pane.id, rect);
  });
  const terminal = document.createElement('div'); terminal.className = 'terminal';
  tile.append(head, terminal);
  for (const direction of ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw']) {
    const resize = document.createElement('div');
    resize.className = `resize-handle resize-${direction}`;
    resize.addEventListener('pointerdown', event => pointerResize(event, pane.id, direction));
    tile.append(resize);
  }
  grid.append(tile);
  setupTerminal(pane, terminal);
  tiles.set(pane.id, tile);
}

function render() {
  grid.hidden = launcherSelected;
  document.querySelector('.launcher-panel').hidden = !launcherSelected;
  for (const action of ['presets', 'add-pane']) {
    document.querySelector(`[data-action="${action}"]`).disabled = launcherSelected;
  }
  grid.replaceChildren();
  updateTabs();
  for (const pane of state.panes) {
    if (!workspace().layout[pane.id]) continue;
    if (tiles.has(pane.id)) grid.append(tiles.get(pane.id));
    else tileFor(pane);
  }
  for (const tile of grid.querySelectorAll('.tile')) {
    tile.classList.toggle('maximized', tile.dataset.pane === workspace().maximized);
  }
  renderPositions();
  requestAnimationFrame(fitAll);
}

async function start() {
  state = await transport.bootstrap();
  if (!state.settings.workspaces.length) {
    const ids = state.panes.filter(p => p.id !== 'launcher').map(p => p.id);
    state.settings.workspaces = [
      { id: crypto.randomUUID(), name: 'Team A', layout: preset(ids.slice(0, 4), 'team') },
      { id: crypto.randomUUID(), name: 'Team B', layout: preset(ids.slice(4, 8), 'team') },
    ];
  }
  for (const space of state.settings.workspaces) if (!space.id) space.id = crypto.randomUUID();
  const savedIndex = state.settings.workspaces.findIndex(space => space.id === state.settings.activeWorkspaceId);
  selected = Math.max(0, savedIndex);
  const mode = state.settings.theme || 'system';
  const light = mode === 'light' || (mode === 'system' && matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.dataset.theme = light ? 'day' : 'night';
  setHealth(mockMode ? 'Mock connection' : 'Connected — local server');
  const launcher = state.panes.find(pane => pane.id === 'launcher');
  const strip = document.querySelector('.launcher-panel');
  if (launcher) setupTerminal(launcher, strip);
  else strip.textContent = 'Launcher unavailable';
  const clientId = crypto.randomUUID();
  transport.connectPresence();
  let missedHeartbeats = 0;
  let heartbeatTimer;
  const heartbeat = () => transport.heartbeat(clientId).then(() => { missedHeartbeats = 0; }).catch(() => {
    missedHeartbeats += 1;
    if (missedHeartbeats >= 5) {
      clearInterval(heartbeatTimer);
      showNotice('Connection to termgrid was lost. Restart the app, then reload. (E_CONNECTION)');
    }
  });
  heartbeat();
  heartbeatTimer = setInterval(heartbeat, 3000);
  render();
}

new ResizeObserver(() => fitAll()).observe(grid);
grid.addEventListener('dragover', event => event.preventDefault());
grid.addEventListener('drop', event => {
  event.preventDefault();
  const id = event.dataTransfer.getData('text/plain');
  if (!workspace().layout[id]) return;
  const bounds = grid.getBoundingClientRect();
  const columnWidth = (grid.clientWidth - 20 + 8) / 12;
  const current = workspace().layout[id];
  changeRect(id, { ...current, x: Math.round((event.clientX - bounds.left - 10) / columnWidth),
    y: Math.round((event.clientY - bounds.top - 8 + grid.scrollTop) /
      (parseFloat(getComputedStyle(grid).gridAutoRows) + parseFloat(getComputedStyle(grid).rowGap))) });
});

document.querySelector('[data-action="add-workspace"]').addEventListener('click', () => {
  promptName('Name workspace', '', name => {
    state.settings.workspaces.push({ id: crypto.randomUUID(), name, layout: {} });
    selectWorkspace(state.settings.workspaces.length - 1);
  });
});
document.querySelector('[data-action="presets"]').addEventListener('click', () => {
  choose('Layout preset', [['team', 'Team'], ['stack', 'Stack'], ['focus', 'Focus']], value => {
    workspace().layout = preset(Object.keys(workspace().layout), value);
    state.settings.preset = value;
    scheduleSave();
    renderPositions();
    requestAnimationFrame(fitAll);
  });
});
document.querySelector('[data-action="theme"]').addEventListener('click', () => {
  choose('Theme', [['system', 'System'], ['light', 'Day'], ['dark', 'Night']], applyTheme);
});
document.querySelector('[data-action="add-pane"]').addEventListener('click', () => {
  const assigned = new Set(state.settings.workspaces.flatMap(space => Object.keys(space.layout)));
  const available = state.panes.filter(pane => pane.id !== 'launcher' && !assigned.has(pane.id));
  if (!available.length) { showNotice('All available panes are already on a workspace.'); return; }
  choose('Add pane', available.map(pane => [pane.id, pane.title]), async id => {
    const pane = available.find(item => item.id === id);
    if (pane.status !== 'running') {
      const result = await transport.action(id, 'start');
      if (result?.pane) Object.assign(pane, result.pane);
    }
    workspace().layout = place(workspace().layout, id, { x: 0, y: 0, w: 6, h: 8 });
    scheduleSave();
    render();
  });
});
document.querySelector('[data-action="settings"]').addEventListener('click', () => {
  choose('Settings', [...(launcherSelected ? [] : [['rename', 'Rename workspace'], ['remove', 'Remove workspace']]),
    ['font', 'Terminal font size'], ['scrollback', 'Terminal scrollback']], value => {
    if (value === 'rename') promptName('Rename workspace', workspace().name, name => {
      workspace().name = name; scheduleSave(); updateTabs();
    });
    else if (value === 'font' || value === 'scrollback') {
      const font = value === 'font';
      promptNumber(font ? 'Terminal font size' : 'Terminal scrollback',
        state.settings[font ? 'fontSize' : 'scrollback'], font ? 10 : 100, font ? 32 : 100000, number => {
          const key = font ? 'fontSize' : 'scrollback';
          state.settings[key] = number;
          for (const entry of terminals.values()) entry.term.options[key] = number;
          scheduleSave();
          requestAnimationFrame(fitAll);
        });
    }
    else if (state.settings.workspaces.length === 1) showNotice('At least one workspace is required.');
    else confirmAction('Remove workspace?', 'Panes on this workspace will be removed from the layout.', () => {
      state.settings.workspaces.splice(selected, 1); selectWorkspace(0);
    });
  });
});
window.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    if (workspace().maximized) toggleMaximize(workspace().maximized);
  }
});
window.addEventListener('beforeunload', event => {
  if (!mockMode && state?.panes.some(pane => pane.status === 'running')) {
    // Browsers use their own wording and may show this for reload as well as close.
    event.preventDefault();
    event.returnValue = '';
  }
});
start().catch(() => showNotice('Workspace could not load. Reload the page. (E_BOOTSTRAP)'));
