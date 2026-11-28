// Workspace UI with an optional disposable mock transport.
import { MockTransport } from './mock.js';
import { ServerTransport } from './transport.js';
import { DragBuffer } from './drag-buffer.js';
import { place, swap, snapEdge, clampViewport, fitsDrop, autoRetile, addRetiled, removeRetiled } from './grid.js';
import { MAX_AGENT_NAME, suggestAgentName } from './agent-name.js';
import { agentLabel, paneChoices } from './pane-options.js';
import { confirmExitNeeded } from './exit-confirm.js';
import { installSelectionCopy } from './selection-copy.js';
import { preferences, validatePreferences } from './settings-preferences.js';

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
let layoutWrites = Promise.resolve();
let layoutConflict;
let savedSettings;
let settingsGeneration = 0;
let paneLayoutPending = false;
let dragging = null;
let noticeTimer;
let revealedWorkspaceId = null;
let editingWorkspaceId = null;

const icons = {
  terminal: 'M3 5h18v14H3z M6 9l3 3-3 3 M11 16h5',
  claude: 'M12 3v18 M3 12h18 M5.6 5.6l12.8 12.8 M18.4 5.6L5.6 18.4',
  agy: 'M12 3l2.6 5.4L20 11l-5.4 2.6L12 19l-2.6-5.4L4 11l5.4-2.6z',
  codex: 'M8 6l-5 6 5 6 M16 6l5 6-5 6 M14 4l-4 16',
  custom: 'M4 5h16v14H4z M7 9l3 3-3 3 M12 16h4',
  maximize: 'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5',
  restart: 'M20 7v5h-5 M19 12a7 7 0 1 1-2-5',
  start: 'M7 4l12 8-12 8z',
  copy: 'M8 8h12v12H8z M4 16V4h12',
  close: 'M5 5l14 14 M19 5L5 19',
  trash: 'M4 7h16 M9 7V4h6v3 M7 7l1 13h8l1-13 M10 10v7 M14 10v7',
  settings: 'M12 3v2 M12 19v2 M3 12h2 M19 12h2 M5.6 5.6L7 7 M17 17l1.4 1.4 M18.4 5.6L17 7 M7 17l-1.4 1.4 M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
  shield: 'M12 3l7 3v5c0 4.5-2.7 7.5-7 10-4.3-2.5-7-5.5-7-10V6z M12 3v18',
  theme: 'M12 3a9 9 0 1 0 9 9H12z M12 3v9h9A9 9 0 0 0 12 3z',
  keyboard: 'M3 6h18v12H3z M6 9h1 M10 9h1 M14 9h1 M18 9h1 M6 12h1 M10 12h1 M14 12h1 M18 12h1 M8 15h8',
  behavior: 'M4 7h16 M4 17h16 M8 4v6 M16 14v6',
  mute: 'M4 9h4l5-4v14l-5-4H4z M17 9l4 6 M21 9l-4 6',
  visual: 'M2 12s4-6 10-6 10 6 10 6-4 6-10 6S2 12 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z',
  bell: 'M5 17h14l-2-3V10a5 5 0 0 0-10 0v4z M10 20h4',
  reset: 'M4 8V4 M4 4h4 M4 4l3 3a7 7 0 1 1-1 9',
  export: 'M12 3v12 M8 11l4 4 4-4 M4 18v3h16v-3',
  import: 'M12 16V4 M8 8l4-4 4 4 M4 18v3h16v-3',
  check: 'M4 12l5 5L20 6',
  edit: 'M4 20l4-1 11-11-3-3L5 16z M14 7l3 3',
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

// Match localhost-dashboard's agent badges in the agent picker.
function agentBadge(role) {
  const badge = document.createElement('span');
  badge.className = 'agent-badge';
  badge.dataset.role = role;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const paths = { codex: "M22.28 9.82a5.98 5.98 0 0 0-.52-4.91 6.05 6.05 0 0 0-6.51-2.9A6.07 6.07 0 0 0 4.98 4.18a5.98 5.98 0 0 0-4 2.9 6.05 6.05 0 0 0 .74 7.1 5.98 5.98 0 0 0 .51 4.91 6.05 6.05 0 0 0 6.51 2.9 5.98 5.98 0 0 0 4.5 2.01 6.06 6.06 0 0 0 5.77-4.2 5.99 5.99 0 0 0 4-2.9 6.06 6.06 0 0 0-.73-7.08Zm-9.02 12.61a4.48 4.48 0 0 1-2.88-1.04l.14-.08 4.78-2.76a.8.8 0 0 0 .39-.68v-6.74l2.02 1.17a.07.07 0 0 1 .04.05v5.58a4.5 4.5 0 0 1-4.49 4.5Zm-9.66-4.13a4.47 4.47 0 0 1-.54-3.01l.14.08 4.78 2.76a.77.77 0 0 0 .78 0l5.84-3.37v2.33a.08.08 0 0 1-.03.06l-4.84 2.79a4.5 4.5 0 0 1-6.13-1.64ZM2.34 7.9a4.49 4.49 0 0 1 2.37-1.97V11.6a.77.77 0 0 0 .39.68l5.81 3.35-2.02 1.17a.08.08 0 0 1-.07 0l-4.83-2.79A4.5 4.5 0 0 1 2.34 7.9Zm16.6 3.85-5.84-3.37 2.02-1.16a.08.08 0 0 1 .07 0l4.83 2.79a4.5 4.5 0 0 1-.68 8.11v-5.68a.79.79 0 0 0-.4-.69Zm2.01-3.02-.14-.09-4.77-2.78a.78.78 0 0 0-.79 0L9.41 9.23V6.9a.07.07 0 0 1 .03-.06l4.83-2.79a4.5 4.5 0 0 1 6.68 4.68ZM8.31 12.86l-2.02-1.16a.08.08 0 0 1-.04-.06V6.07a4.5 4.5 0 0 1 7.38-3.45l-.14.08-4.78 2.76a.8.8 0 0 0-.4.68v6.72Zm1.1-2.37 2.6-1.5 2.6 1.5v3l-2.6 1.5-2.6-1.5v-3Z", antigravity: "M12 2C12.9 7.4 16.6 11.1 22 12C16.6 12.9 12.9 16.6 12 22C11.1 16.6 7.4 12.9 2 12C7.4 11.1 11.1 7.4 12 2Z" };
  if (role === 'claude') {
    svg.setAttribute('fill', 'none'); svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2.4'); svg.setAttribute('stroke-linecap', 'round');
    for (const coords of [[12,3,12,21],[3,12,21,12],[5.6,5.6,18.4,18.4],[18.4,5.6,5.6,18.4]]) {
      const line = document.createElementNS(svg.namespaceURI, 'line');
      ['x1','y1','x2','y2'].forEach((name, i) => line.setAttribute(name, coords[i])); svg.append(line);
    }
  } else {
    svg.setAttribute('fill', 'currentColor');
    const path = document.createElementNS(svg.namespaceURI, 'path'); path.setAttribute('d', paths[role]); svg.append(path);
  }
  badge.append(svg); return badge;
}

function showNotice(message) {
  clearTimeout(noticeTimer);
  notice.querySelector('.notice-undo').hidden = true;
  notice.querySelector('.notice-text').textContent = message;
  notice.hidden = false;
  if (!/\((E_[A-Z_]+|layout_conflict)\)/.test(message)) noticeTimer = setTimeout(() => { notice.hidden = true; }, 5000);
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
function addPaneToWorkspace(space, id) {
  space.layout = addRetiled(space.layout, id);
  space.maximized = null;
}
function activateNewWorkspace(space) {
  if (!state.settings.workspaces.includes(space)) {
    state.settings.workspaces.push(space);
    selectWorkspace(state.settings.workspaces.length - 1);
  }
}
function removePaneFromWorkspace(space, id) { space.layout = removeRetiled(space.layout, id); space.maximized = null; }
function paneName(pane) { return pane.displayName || pane.agentName || pane.title; }
function selectWorkspace(index) {
  revealedWorkspaceId = null; editingWorkspaceId = null;
  selected = index;
  state.settings.activeWorkspaceId = workspace().id;
  scheduleSave();
  render();
}
function scheduleSave() {
  const settings = structuredClone(state.settings);
  const generation = settingsGeneration;
  writeLayout(revision => generation === settingsGeneration ? transport.saveSettings(settings, revision) : null, settings).catch(error => {
    if (generation !== settingsGeneration) return;
    settingsGeneration += 1;
    applySavedSettings(savedSettings);
    showNotice(`Settings could not be saved. ${error.message} (E_SETTINGS_SAVE)`);
  });
}

function applySavedSettings(settings, workspaceId = settings.activeWorkspaceId) {
  state.settings = structuredClone(settings);
  selected = Math.max(0, state.settings.workspaces.findIndex(space => space.id === workspaceId));
  revealedWorkspaceId = null;
  editingWorkspaceId = null;
  applyTheme(state.settings.theme || 'system');
  render();
}

function writeLayout(write, settings) {
  const operation = layoutWrites.then(async () => {
    if (layoutConflict) throw layoutConflict;
    try {
      const result = await write(state.revision);
      if (result?.revision !== undefined) state.revision = result.revision;
      if (result && (result.settings || settings)) savedSettings = structuredClone(result.settings || settings);
      return result;
    } catch (error) {
      if (error.code === 'layout_conflict') layoutConflict = error;
      throw error;
    }
  });
  layoutWrites = operation.catch(() => {});
  return operation;
}

async function writePaneLayout(write, apply) {
  const header = document.querySelector('.topbar');
  const generation = settingsGeneration;
  paneLayoutPending = header.inert = grid.inert = true;
  try {
    await writeLayout(async revision => {
      if (generation !== settingsGeneration) throw new Error('The previous layout edit could not be saved. Try again. (E_SETTINGS_SAVE)');
      return write(revision);
    }).then(apply);
  } finally {
    paneLayoutPending = header.inert = grid.inert = false;
  }
}

async function addCatalogPane(target, options) {
  const isNewWorkspace = !state.settings.workspaces.some(space => space.id === target.id);
  const request = { ...options, workspaceId: target.id };
  if (isNewWorkspace) request.workspaceName = target.name;
  let pane;
  await writePaneLayout(revision => transport.createLayoutPane(request, revision), created => {
    pane = created.pane;
    state.panes.push(pane);
    applySavedSettings(created.settings, target.id);
  });
  await paneAction(pane, 'start');
}

function applyTheme(mode) {
  state.settings.theme = mode;
  const light = mode === 'light' || (mode === 'system' && matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.dataset.theme = light ? 'day' : 'night';
  try { localStorage.setItem('termgrid-theme', mode); } catch { /* storage is optional */ }
  const names = { system: 'System', light: 'Day', dark: 'Night' };
  const next = { system: 'light', light: 'dark', dark: 'system' };
  const control = document.querySelector('[data-action="theme"]');
  control.dataset.tooltip = `Theme: ${names[mode]}; switch to ${names[next[mode]]}`;
  control.setAttribute('aria-label', control.dataset.tooltip);
  for (const entry of terminals.values()) applyTerminalAppearance(entry.term);
}

const terminalPalettes = {
  'dark-slate': { background: '#111622', foreground: '#e2e8f0', cursor: '#e2e8f0' },
  'high-contrast': { background: '#000000', foreground: '#ffffff', cursor: '#ffffff' },
  light: { background: '#ffffff', foreground: '#172033', cursor: '#172033' },
};
const terminalFonts = ['Consolas', 'Cascadia Mono', 'JetBrains Mono', 'Fira Code', 'monospace'];
function terminalTheme() {
  const palette = state.settings.terminalPalette;
  const key = palette === 'match-app' ? (document.documentElement.dataset.theme === 'day' ? 'light' : 'dark-slate') : palette;
  return Object.hasOwn(terminalPalettes, key) ? terminalPalettes[key] : terminalPalettes['dark-slate'];
}
function applyTerminalAppearance(term) {
  const theme = terminalTheme();
  term.options.theme = theme;
  term.options.fontFamily = `${terminalFonts.includes(state.settings.fontFamily) ? state.settings.fontFamily : 'Consolas'}, monospace`;
  term.options.fontSize = state.settings.fontSize || 14;
  term.options.cursorStyle = ['block', 'bar', 'underline'].includes(state.settings.cursorStyle) ? state.settings.cursorStyle : 'block';
  term.options.cursorBlink = state.settings.cursorBlink !== false;
  term.element?.parentElement?.style.setProperty('--terminal-background', theme.background);
}

function updateTabs() {
  if (editingWorkspaceId) return;
  tabs.replaceChildren();
  state.settings.workspaces.forEach((space, index) => {
    const tab = document.createElement('div');
    tab.className = 'tab';
    tab.setAttribute('role', 'button'); tab.tabIndex = 0;
    tab.draggable = true;
    tab.dataset.workspaceIndex = String(index);
    const paneIds = Object.keys(space.layout);
    const paneStates = paneIds.map(id => state.panes.find(p => p.id === id)?.status);
    const dot = document.createElement('span');
    dot.className = 'tab-status';
    dot.dataset.status = !paneIds.length ? 'empty' : paneStates.every(status => status === 'running') ? 'running' : 'attention';
    dot.setAttribute('aria-hidden', 'true');
    const label = document.createElement('span'); label.className = 'tab-label'; label.textContent = space.name;
    tab.append(dot, label);
    tab.setAttribute('aria-selected', String(index === selected));
    const activate = () => {
      if (selected !== index) { selectWorkspace(index); return; }
      revealedWorkspaceId = space.id; updateTabs();
      tabs.querySelector(`[data-workspace-index="${index}"]`)?.focus();
    };
    label.addEventListener('click', activate);
    tab.addEventListener('click', event => { if (event.target === tab || event.target === dot) activate(); });
    if (revealedWorkspaceId === space.id) {
      tab.append(button('Rename tab (F2)', 'edit', () => beginTabRename(space)));
      const close = button('Close tab', 'close', () => closeWorkspace(space), true);
      if (state.settings.workspaces.length <= 1) {
        close.disabled = true; close.dataset.tooltip = 'Cannot close the last workspace';
        close.setAttribute('aria-label', close.dataset.tooltip);
      }
      tab.append(close);
    }
    tab.addEventListener('dragstart', event => {
      event.dataTransfer.setData('application/x-termgrid-tab', String(index));
      event.dataTransfer.effectAllowed = 'move';
    });
    tab.addEventListener('keydown', event => {
      if (event.target !== tab) return;
      if (event.key === 'F2') { event.preventDefault(); beginTabRename(space); return; }
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); activate(); return; }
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
      tabs.children[target].focus();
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
      removePaneFromWorkspace(workspace(), id);
      addPaneToWorkspace(space, id);
      scheduleSave();
      render();
    });
    tabs.append(tab);
  });
}

function beginTabRename(space) {
  const index = state.settings.workspaces.indexOf(space);
  if (index < 0) return;
  if (selected !== index) selectWorkspace(index);
  revealedWorkspaceId = space.id; editingWorkspaceId = space.id;
  const tab = tabs.querySelector(`[data-workspace-index="${index}"]`);
  if (!tab) { editingWorkspaceId = null; return; }
  tab.draggable = false; tab.replaceChildren();
  const input = document.createElement('input');
  input.className = 'tab-rename'; input.value = space.name; input.maxLength = 40;
  input.setAttribute('aria-label', 'Tab name');
  const finish = save => {
    if (save && !input.value.trim()) { input.setCustomValidity('Enter a workspace name.'); input.reportValidity(); return; }
    if (save) { space.name = input.value.trim(); scheduleSave(); }
    editingWorkspaceId = null; revealedWorkspaceId = null; updateTabs();
    tabs.querySelector(`[data-workspace-index="${index}"]`)?.focus();
  };
  input.addEventListener('input', () => input.setCustomValidity(''));
  input.addEventListener('keydown', event => {
    event.stopPropagation();
    if (event.key === 'Enter') { event.preventDefault(); finish(true); }
    if (event.key === 'Escape') { event.preventDefault(); finish(false); }
  });
  const save = button('Save tab name', 'check', () => finish(true)); save.classList.add('primary-action');
  tab.append(input, button('Cancel rename', 'close', () => finish(false)), save);
  input.focus(); input.select();
}

function closeWorkspace(space) {
  if (state.settings.workspaces.length <= 1 || !state.settings.workspaces.includes(space)) return;
  const remove = () => {
    const index = state.settings.workspaces.indexOf(space);
    if (index < 0 || state.settings.workspaces.length <= 1) return;
    const active = workspace(), wasSelected = active === space;
    state.settings.workspaces.splice(index, 1);
    selected = wasSelected ? Math.min(index, state.settings.workspaces.length - 1) : state.settings.workspaces.indexOf(active);
    state.settings.activeWorkspaceId = workspace().id;
    revealedWorkspaceId = null; scheduleSave(); render();
    if (!Object.keys(space.layout).length) {
      showNotice(`Closed tab “${space.name}”`);
      const undo = notice.querySelector('.notice-undo'); undo.hidden = false;
      undo.onclick = () => {
        if (state.settings.workspaces.some(item => item.id === space.id)) return;
        const current = workspace();
        state.settings.workspaces.splice(Math.min(index, state.settings.workspaces.length), 0, space);
        selected = state.settings.workspaces.indexOf(current);
        scheduleSave(); render(); notice.hidden = true; clearTimeout(noticeTimer);
      };
    }
  };
  if (Object.keys(space.layout).length) confirmAction(`Close tab “${space.name}”?`, 'The tab and layout will be removed. Its panes will no longer appear in a tab.', remove, 'Close tab', true);
  else remove();
}

document.addEventListener('pointerdown', event => {
  if (!revealedWorkspaceId || event.target.closest('.tab[data-workspace-index]')) return;
  editingWorkspaceId = null; revealedWorkspaceId = null; updateTabs();
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && revealedWorkspaceId && !editingWorkspaceId) {
    event.stopPropagation(); revealedWorkspaceId = null; updateTabs();
  }
}, true);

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
    if (!workspace().layout[id]) continue;
    try {
      entry.fit.fit();
      if (entry.owner) entry.socket.send(JSON.stringify({ resize: [entry.term.cols, entry.term.rows] }));
    } catch { /* hidden or not yet measurable */ }
  }
}

function setupTerminal(pane, element) {
  const term = new Terminal({ scrollback: state.settings.scrollback || 5000 });
  applyTerminalAppearance(term);
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(element);
  applyTerminalAppearance(term);
  const pasteText = text => {
    if (term.options.disableStdin || !text) return;
    const generation = entry.generation;
    const perform = () => { if (!term.options.disableStdin && entry.generation === generation) { term.focus(); term.paste(text); } };
    if (state.settings.multilinePasteGuard === true && /[\r\n]/.test(text)) {
      if (dialog.open) { showNotice('Close the open dialog before pasting multiple lines.'); return; }
      confirmAction('Paste multiple lines?', 'This will send multiple lines to the terminal.', perform);
    } else perform();
  };
  element.addEventListener('paste', event => {
    if (state.settings.multilinePasteGuard !== true || !/[\r\n]/.test(event.clipboardData?.getData('text/plain') || '')) return;
    event.preventDefault(); event.stopImmediatePropagation();
    pasteText(event.clipboardData.getData('text/plain'));
  }, true);
  element.addEventListener('mousedown', event => {
    if (event.button !== 2) return;
    if (term.hasSelection()) return;
    event.stopImmediatePropagation();
    if (state.settings.rightClick === 'paste') event.preventDefault();
  }, true);
  element.addEventListener('contextmenu', event => {
    if (term.hasSelection()) return;
    event.stopImmediatePropagation();
    if (state.settings.rightClick !== 'paste') return;
    event.preventDefault();
    if (term.options.disableStdin) return;
    if (!navigator.clipboard?.readText) { showNotice('Clipboard read unavailable. Use Ctrl+V or allow clipboard access. (E_CLIPBOARD)'); return; }
    navigator.clipboard.readText().then(pasteText, () => showNotice('Could not read the clipboard. Use Ctrl+V or allow clipboard access. (E_CLIPBOARD)'));
  }, true);
  installSelectionCopy(term, element, () => state.settings.copyOnSelection === true, showNotice);
  try {
    const webgl = new WebglAddon.WebglAddon();
    webgl.onContextLoss(() => webgl.dispose());
    term.loadAddon(webgl);
  } catch { /* xterm DOM renderer remains available */ }
  const entry = { term, fit, socket: null, pending: new DragBuffer(), owner: mockMode, generation: 0, replaying: false, replayEpoch: 0 };
  term.onBell(() => {
    if (entry.replaying) return;
    if (state.settings.attentionAlert === 'visual') {
      element.classList.remove('terminal-attention'); void element.offsetWidth; element.classList.add('terminal-attention');
    } else if (state.settings.attentionAlert === 'bell') {
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!AudioContext) return;
        const audio = new AudioContext(), oscillator = audio.createOscillator(), gain = audio.createGain();
        oscillator.frequency.value = 880; gain.gain.value = 0.04; oscillator.connect(gain); gain.connect(audio.destination);
        oscillator.start(); oscillator.stop(audio.currentTime + 0.1); oscillator.onended = () => audio.close();
      } catch { /* audio may be unavailable or blocked by the browser */ }
    }
  });
  // Historical color queries have already been answered; replying again sends
  // unsolicited escape sequences into the currently running program.
  for (const code of [10, 11]) term.parser.registerOscHandler(code, data => entry.replaying && data === '?');
  entry.endReplay = epoch => term.write('', () => {
    if (entry.replayEpoch === epoch) entry.replaying = false;
  });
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
      entry.replayEpoch += 1;
      entry.replaying = state.replayBoundary === true;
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
        status.dataset.tooltip = 'exited';
      }
      term.write(`\r\n\x1b[33mProcess exited (code ${Number(code)}). Use Restart in the header.\x1b[0m\r\n`);
    }, owner => { if (generation === entry.generation) reflectOwnership(owner); }, () => {
      if (generation !== entry.generation) return;
      if (dragging === pane.id) {
        if (!entry.pending.markReplayEnd(entry.replayEpoch)) entry.stop();
      } else entry.endReplay(entry.replayEpoch);
    });
  };
  if (pane.status === 'running' || pane.status === 'exited') entry.reconnect();
  else entry.socket = { send() {}, close() {} };
  if (pane.status === 'starting') term.write('Starting...');
  else if (pane.status === 'failed') term.write(`Startup failed: ${pane.startError || 'Unknown error.'}\r\nUse Start in the header to retry.`);
  else if (pane.status !== 'running' && pane.status !== 'exited') term.write('Pane is not running. Use Start in the header.');
  term.textarea.addEventListener('focus', () => entry.socket.send(JSON.stringify({ focus: true })));
  term.onData(data => { if (entry.owner) entry.socket.send(new TextEncoder().encode(data)); });
  terminals.set(pane.id, entry);
}

function flush(id) {
  const entry = terminals.get(id);
  if (!entry) return;
  const pending = entry.pending.take();
  if (pending.overflow) entry.reconnect();
  else for (const frame of pending.frames) {
    if (!(frame instanceof Uint8Array)) entry.endReplay(frame.replayEnd);
    else entry.term.write(frame);
  }
}

function confirmAction(title, message, action, destructiveLabel = null, enterConfirms = false) {
  dialog.querySelector('.dialog-title').textContent = title;
  dialog.querySelector('.dialog-body').textContent = message;
  const confirm = dialog.querySelector('.dialog-actions [value="confirm"]');
  const onKeydown = event => {
    if (event.key === 'Enter' && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      dialog.querySelector('form').requestSubmit(confirm);
    }
  };
  if (enterConfirms) dialog.addEventListener('keydown', onKeydown);
  if (destructiveLabel) { confirm.textContent = destructiveLabel; confirm.classList.add('destructive-action'); }
  dialog.returnValue = '';
  dialog.addEventListener('close', async function onClose() {
    dialog.removeEventListener('keydown', onKeydown);
    if (destructiveLabel) { confirm.textContent = 'Confirm'; confirm.classList.remove('destructive-action'); }
    if (dialog.returnValue === 'confirm') {
      try { await action(); }
      catch (error) { showNotice(error.message || 'Action failed. Try again. (E_ACTION)'); }
    }
  }, { once: true });
  dialog.showModal();
  if (destructiveLabel) dialog.querySelector('.dialog-actions [value="cancel"]').focus();
}

function confirmRestart(pane) {
  const title = dialog.querySelector('.dialog-title');
  const body = dialog.querySelector('.dialog-body');
  const cancel = dialog.querySelector('.dialog-actions [value="cancel"]');
  const confirm = dialog.querySelector('.dialog-actions [value="confirm"]');
  title.textContent = `Restart pane “${paneName(pane)}”?`;
  body.hidden = true;
  dialog.classList.add('restart-confirm');
  for (const [control, label, icon] of [[cancel, 'Cancel restart', 'close'], [confirm, 'Restart pane', 'check']]) {
    control.classList.add('icon-button');
    control.setAttribute('aria-label', label);
    control.title = label;
    control.replaceChildren(svgIcon(icon));
  }
  confirm.classList.add('primary-action');
  const onKeydown = event => {
    if (event.key === 'Enter' && !event.isComposing && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      event.preventDefault();
      dialog.querySelector('form').requestSubmit(confirm);
    }
  };
  dialog.addEventListener('keydown', onKeydown);
  dialog.returnValue = '';
  dialog.addEventListener('close', async () => {
    dialog.removeEventListener('keydown', onKeydown);
    dialog.classList.remove('restart-confirm');
    body.hidden = false;
    for (const [control, label] of [[cancel, 'Cancel'], [confirm, 'Confirm']]) {
      control.classList.remove('icon-button', 'primary-action');
      control.removeAttribute('aria-label'); control.removeAttribute('title');
      control.textContent = label;
    }
    if (dialog.returnValue === 'confirm') {
      try { await paneAction(pane, 'restart'); }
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
  const actions = dialog.querySelector('.dialog-actions');
  actions.hidden = true;
  const row = document.createElement('div');
  row.className = 'workspace-name-row';
  const confirm = document.createElement('button');
  confirm.type = 'submit'; confirm.value = 'confirm'; confirm.className = 'icon-button primary-action';
  confirm.setAttribute('aria-label', 'Add workspace'); confirm.title = 'Add workspace';
  confirm.append(svgIcon('check'));
  const cancel = document.createElement('button');
  cancel.type = 'submit'; cancel.value = 'cancel'; cancel.formNoValidate = true; cancel.className = 'icon-button';
  cancel.setAttribute('aria-label', 'Cancel'); cancel.title = 'Cancel';
  cancel.append(svgIcon('close'));
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      dialog.querySelector('form').requestSubmit(confirm);
    }
  });
  row.append(input, cancel, confirm);
  body.append(row);
  dialog.returnValue = '';
  dialog.addEventListener('close', () => {
    actions.hidden = false;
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
  const space = workspace();
  const result = await transport.action(pane.id, action);
  if (result?.pane) Object.assign(pane, result.pane);
  const entry = terminals.get(pane.id);
  if (entry) { entry.stop(); entry.term.dispose(); terminals.delete(pane.id); }
  tiles.get(pane.id)?.remove();
  tiles.delete(pane.id);
  if (action === 'stop' && state.settings.workspaces.includes(space)) {
    removePaneFromWorkspace(space, pane.id);
    scheduleSave();
  }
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

function pointerDrag(event, pane, tile, head) {
  if (event.button !== 0 || event.target.closest('button')) return;
  event.preventDefault();
  head.focus({ preventScroll: true });
  const startX = event.clientX, startY = event.clientY;
  const rect = tile.getBoundingClientRect();
  const offsetX = startX - rect.left, offsetY = startY - rect.top;
  let active = false, target = null, preview, pill;
  const clearTarget = () => {
    document.querySelectorAll('.drop-target, .swap-target').forEach(el => el.classList.remove('drop-target', 'swap-target'));
    preview?.remove(); preview = null;
  };
  const move = e => {
    if (!active && Math.hypot(e.clientX - startX, e.clientY - startY) < 5) return;
    if (!active) {
      active = true; dragging = pane.id; tile.classList.add('origin-placeholder');
      pill = document.createElement('div'); pill.className = 'drag-pill';
      pill.append(head.firstElementChild.cloneNode(true), document.createTextNode(paneName(pane)));
      document.body.append(pill);
    }
    pill.style.left = `${e.clientX + 12}px`; pill.style.top = `${e.clientY + 12}px`;
    clearTarget(); target = null;
    const under = document.elementFromPoint(e.clientX, e.clientY);
    const tab = under?.closest('.tab[data-workspace-index]');
    if (tab && Number(tab.dataset.workspaceIndex) !== selected) {
      tab.classList.add('drop-target'); target = { type: 'tab', index: Number(tab.dataset.workspaceIndex) }; return;
    }
    const bounds = grid.getBoundingClientRect();
    if (e.clientX < bounds.left || e.clientX > bounds.right || e.clientY < bounds.top || e.clientY > bounds.bottom) return;
    const distances = [['left', e.clientX - bounds.left], ['right', bounds.right - e.clientX],
      ['top', e.clientY - bounds.top], ['bottom', bounds.bottom - e.clientY]].sort((a, b) => a[1] - b[1]);
    if (distances[0][1] <= 36) {
      const edge = distances[0][0];
      target = { type: 'edge', edge };
      preview = document.createElement('div'); preview.className = `edge-preview edge-${edge}`;
      preview.setAttribute('aria-hidden', 'true'); preview.textContent = '⊞'; grid.append(preview); return;
    }
    const other = under?.closest('.tile');
    if (other && other !== tile && workspace().layout[other.dataset.pane]) {
      other.classList.add('swap-target'); target = { type: 'swap', id: other.dataset.pane }; return;
    }
    const style = getComputedStyle(grid), col = (grid.clientWidth - 20 + 8) / 12;
    const row = parseFloat(style.gridAutoRows) + parseFloat(style.rowGap);
    const proposed = clampViewport({ ...workspace().layout[pane.id],
      x: Math.round((e.clientX - offsetX - bounds.left - 10) / col),
      y: Math.round((e.clientY - offsetY - bounds.top - 8 + grid.scrollTop) / row) });
    target = { type: 'open', rect: proposed };
    preview = document.createElement('div'); preview.className = 'grid-preview';
    preview.style.gridColumn = `${proposed.x + 1} / span ${proposed.w}`;
    preview.style.gridRow = `${proposed.y + 1} / span ${proposed.h}`;
    preview.setAttribute('aria-hidden', 'true'); grid.append(preview);
  };
  const finish = e => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', finish);
    window.removeEventListener('pointercancel', cancel);
    window.removeEventListener('blur', cancel);
    if (!active) return;
    clearTarget(); pill.remove(); tile.classList.remove('origin-placeholder');
    if (e.type !== 'pointercancel' && e.type !== 'blur' && target) {
      if (target.type === 'tab') {
        const space = state.settings.workspaces[target.index];
        removePaneFromWorkspace(workspace(), pane.id);
        addPaneToWorkspace(space, pane.id);
        scheduleSave(); render();
      } else {
        let result;
        if (target.type === 'swap') result = swap(workspace().layout, pane.id, target.id);
        else if (target.type === 'edge') result = snapEdge(workspace().layout, pane.id, target.edge);
        else result = place(workspace().layout, pane.id, target.rect);
        if (result && (target.type === 'swap' || fitsDrop(workspace().layout, result))) {
          workspace().layout = result; renderPositions(); scheduleSave();
        } else showNotice('The tiles cannot fit in the workspace at that position.');
      }
    }
    dragging = null; flush(pane.id); fitAll();
  };
  const cancel = e => finish(e);
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', finish);
  window.addEventListener('pointercancel', cancel);
  window.addEventListener('blur', cancel);
}

function paneDialogField(body, labelText, node) {
  const label = document.createElement('label'); label.textContent = labelText;
  node.setAttribute('aria-label', labelText); label.append(node); body.append(label); return node;
}

function addAutoStartField(body, checked) {
  const label = document.createElement('label'); label.className = 'shell-autostart';
  const input = document.createElement('input'); input.type = 'checkbox'; input.checked = checked;
  label.append(input, document.createTextNode(' Start automatically when TermGrid starts')); body.append(label);
  return input;
}

function submitPaneDialogOnEnter(form, confirm) {
  const listener = event => {
    if (event.key !== 'Enter' || event.isComposing || event.target.tagName === 'BUTTON') return;
    event.preventDefault();
    if (!confirm.disabled) form.requestSubmit(confirm);
  };
  form.addEventListener('keydown', listener);
  return () => form.removeEventListener('keydown', listener);
}

function refreshPaneTitle(pane) {
  const tile = tiles.get(pane.id);
  if (!tile) return;
  tile.querySelector('.tile-title').textContent = paneName(pane);
  tile.querySelector('.tile-head').setAttribute('aria-label', `${paneName(pane)}: Alt and arrow keys move; Alt Shift and arrow keys resize`);
}

function agentSettingsDialog(pane) {
  dialog.querySelector('.dialog-title').textContent = 'Configure agent pane';
  const body = dialog.querySelector('.dialog-body');
  body.replaceChildren();
  body.className = 'dialog-body agent-fields';
  const name = paneDialogField(body, 'Pane name', document.createElement('input'));
  name.required = true;
  name.maxLength = 80;
  name.value = paneName(pane);
  const agent = paneDialogField(body, 'AI Agent', document.createElement('input'));
  agent.value = agentLabel(pane.role);
  agent.readOnly = true;

  const form = dialog.querySelector('form');
  const confirm = dialog.querySelector('[value="confirm"]');
  confirm.textContent = 'Save';
  const removeEnterListener = submitPaneDialogOnEnter(form, confirm);
  dialog.returnValue = '';
  dialog.addEventListener('close', async () => {
    removeEnterListener();
    confirm.textContent = 'Confirm';
    body.className = 'dialog-body';
    if (dialog.returnValue !== 'confirm') return;
    try {
      if (state.revision !== undefined) {
        await writePaneLayout(revision => transport.updateLayoutPane(pane.id, { name: name.value.trim() }, revision), updated => {
          Object.assign(pane, updated.pane);
          refreshPaneTitle(pane);
          applySavedSettings(updated.settings, workspace().id);
        });
        showNotice('Pane settings saved.');
        return;
      }
      const updated = await transport.updateAgent(pane.id, { name: name.value.trim() });
      pane.displayName = updated.pane.displayName;
      refreshPaneTitle(pane);
      showNotice('Agent pane settings saved.');
    } catch (error) {
      showNotice(error.message || 'Could not save agent pane settings. Try again. (E_PANE_UPDATE)');
    }
  }, { once: true });
  dialog.showModal();
  name.focus();
  name.select();
}

function shellDialog(targetWorkspace, editedPane = null, initialShell = null, other = false) {
    other = other || editedPane?.shellConfig?.other === true;
    dialog.querySelector('.dialog-title').textContent = other ? (editedPane ? 'Configure Other pane' : 'Add Other pane') : (editedPane ? 'Configure terminal pane' : 'Add terminal pane');
    const body = dialog.querySelector('.dialog-body'); body.replaceChildren(); body.className = 'dialog-body agent-fields';
    const field = (labelText, node) => paneDialogField(body, labelText, node);
    const name = field(other ? 'Name' : 'Pane name', document.createElement('input')); name.required = true; name.maxLength = 80; name.value = editedPane?.title || '';
    const shell = field('Shell', document.createElement('select')); shell.required = true;
    if (other) shell.parentElement.hidden = true;
    const shells = editedPane || other ? (state.shells || []) : paneChoices(state).filter(choice => choice.kind === 'shell');
    for (const option of shells) { const item = document.createElement('option'); item.value = option.id; item.textContent = option.label; shell.append(item); }
    if (editedPane?.shellConfig) shell.value = editedPane.shellConfig.shell;
    else if (initialShell || other) shell.value = other ? 'cmd' : initialShell;
    let nameEdited = Boolean(editedPane);
    const suggestName = () => {
      const label = shell.selectedOptions[0]?.textContent || '';
      const existing = new Set(state.panes.map(pane => paneName(pane).trim().toLowerCase()));
      let candidate = label;
      for (let number = 2; existing.has(candidate.toLowerCase()); number++) candidate = `${label} ${number}`;
      name.value = candidate;
    };
    if (!nameEdited && !other) suggestName();
    name.addEventListener('input', () => { nameEdited = true; });
    shell.addEventListener('change', () => { if (!nameEdited) suggestName(); });
    const cwd = field('Working directory', document.createElement('input')); cwd.required = true; cwd.value = editedPane?.shellConfig?.cwd || (other ? state.currentCwd : state.defaultCwd) || '';
    const command = field(other ? 'Startup command (required)' : 'Startup command (optional)', document.createElement('input')); command.maxLength = 8192; command.required = other; command.value = editedPane?.shellConfig?.command || '';
    const autoStart = addAutoStartField(body, editedPane?.shellConfig?.autoStart === true);
    if (other) autoStart.parentElement.hidden = true;
    const adminLabel = document.createElement('label'); adminLabel.className = 'shell-autostart';
    const elevated = document.createElement('input'); elevated.type = 'checkbox'; elevated.checked = editedPane?.shellConfig?.elevated === true;
    adminLabel.append(elevated, document.createTextNode(' Run as administrator '), svgIcon('shield')); body.append(adminLabel); adminLabel.hidden = other;
    const adminWarning = document.createElement('small'); adminWarning.className = 'admin-warning';
    adminWarning.textContent = 'Start administrator panes manually. Windows may elevate without asking, depending on UAC settings. Only use this if you trust this TermGrid folder and its controllers.';
    function updateAdministratorOptions() {
      autoStart.disabled = elevated.checked;
      if (elevated.checked) autoStart.checked = false;
      adminWarning.hidden = other || !elevated.checked;
    }
    elevated.addEventListener('change', updateAdministratorOptions);
    updateAdministratorOptions(); body.append(adminWarning);
    const confirm = dialog.querySelector('[value="confirm"]'); confirm.textContent = editedPane ? 'Save' : 'Create & start'; confirm.disabled = !shell.options.length;
    if (!shell.options.length) { const error = document.createElement('p'); error.textContent = 'No supported shell was found. Install Command Prompt or PowerShell and restart.'; body.append(error); }
    if (editedPane) { const hint = document.createElement('small'); hint.textContent = 'Changes apply when this pane is next started.'; body.append(hint); }
    const form = dialog.querySelector('form');
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm);
    const validate = event => { if (event.submitter?.value === 'confirm' && (!name.value.trim() || !name.reportValidity() || !cwd.reportValidity() || (other && !command.value.trim()) || !command.reportValidity())) event.preventDefault(); };
    form.addEventListener('submit', validate); dialog.returnValue = '';
    dialog.addEventListener('close', async () => {
      form.removeEventListener('submit', validate); removeEnterListener(); const result = dialog.returnValue; confirm.textContent = 'Confirm'; confirm.disabled = false; body.className = 'dialog-body';
      try {
        if (result !== 'confirm') return;
        const options = { name: name.value.trim(), shell: shell.value, cwd: cwd.value, command: command.value, autoStart: autoStart.checked, elevated: !other && elevated.checked, other };
        if (state.revision !== undefined) {
          const { name, cwd, command, autoStart, elevated } = options;
          const overrides = { name, cwd, command, autoStart, elevated, template: options.shell };
          if (editedPane) {
            await writePaneLayout(revision => transport.updateLayoutPane(editedPane.id, overrides, revision), updated => {
              Object.assign(editedPane, updated.pane);
              refreshPaneTitle(editedPane);
              applySavedSettings(updated.settings, workspace().id);
            });
            showNotice('Saved. Changes take effect the next time this pane starts.');
          } else {
            await addCatalogPane(targetWorkspace, overrides);
          }
          return;
        }
        if (editedPane) {
          const updated = await transport.updateShell(editedPane.id, options); Object.assign(editedPane, updated.pane);
          refreshPaneTitle(editedPane);
          render(); showNotice('Saved. Changes take effect the next time this pane starts.'); return;
        }
        const created = await transport.createShell(options);
        const pane = created.pane; state.panes.push(pane);
        let started;
        try { started = await transport.action(pane.id, 'start'); }
        catch (error) {
          if (options.elevated) { addPaneToWorkspace(targetWorkspace, pane.id); activateNewWorkspace(targetWorkspace); scheduleSave(); render(); }
          throw error;
        }
        if (started?.pane) Object.assign(pane, started.pane); else pane.status = 'running';
        addPaneToWorkspace(targetWorkspace, pane.id); activateNewWorkspace(targetWorkspace); scheduleSave(); render();
      } catch (error) { showNotice(error.message || 'Could not add terminal. Try again. (E_PANE_CREATE)'); }
    }, { once: true });
    dialog.showModal(); name.focus(); name.select();
}

function tileFor(pane) {
  const tile = document.createElement('section');
  tile.className = 'tile';
  tile.dataset.pane = pane.id;
  const head = document.createElement('header');
  head.className = 'tile-head';
  head.tabIndex = 0;
  head.setAttribute('aria-label', `${paneName(pane)}: Alt and arrow keys move; Alt Shift and arrow keys resize`);
  const role = ['claude', 'antigravity', 'codex'].includes(pane.role) ? pane.role
    : /^claude/i.test(pane.id) ? 'claude' : /^agy/i.test(pane.id) ? 'antigravity' : /^codex/i.test(pane.id) ? 'codex' : null;
  const icon = role ? agentBadge(role) : document.createElement('span');
  if (role) {
    icon.classList.add('tile-agent-badge');
    icon.dataset.tooltip = agentLabel(role);
    icon.setAttribute('aria-label', icon.dataset.tooltip);
    icon.setAttribute('role', 'img');
  } else {
    icon.className = 'role-icon'; icon.append(svgIcon('custom')); icon.setAttribute('aria-hidden', 'true');
  }
  const title = document.createElement('span'); title.className = 'tile-title'; title.textContent = paneName(pane);
  const readOnly = document.createElement('span'); readOnly.className = 'read-only'; readOnly.textContent = 'Read only';
  readOnly.hidden = mockMode;
  const status = document.createElement('span'); status.className = 'tile-status'; status.textContent = '●'; status.dataset.tooltip = pane.status || 'unknown'; status.tabIndex = 0;
  status.dataset.status = pane.status || 'unknown';
  status.setAttribute('role', 'img'); status.setAttribute('aria-label', pane.status || 'unknown');
  head.append(icon, title, readOnly, status);
  if (pane.administrator === true) {
    const shield = svgIcon('shield'); shield.classList.add('admin-badge'); shield.dataset.tooltip = 'Administrator terminal'; shield.setAttribute('role', 'img'); shield.setAttribute('aria-label', 'Administrator terminal'); shield.removeAttribute('aria-hidden'); head.append(shield);
  }
  head.append(button('Maximize or restore', 'maximize', () => toggleMaximize(pane.id)));
  if (pane.role === 'shell' && pane.shellConfig) head.append(button('Configure pane', 'settings', () => shellDialog(workspace(), pane)));
  else if (pane.agentConfig) head.append(button('Configure pane', 'settings', () => agentSettingsDialog(pane)));
  if (pane.status === 'running') {
    head.append(button('Restart pane', 'restart', () => confirmRestart(pane)));
  } else if (pane.status !== 'starting') {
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
  head.append(button('Close pane', 'close', () => confirmAction('Close pane?', `Stop ${paneName(pane)}?`, async () => {
    await paneAction(pane, 'stop');
  }), true));
  head.addEventListener('dblclick', () => toggleMaximize(pane.id));
  head.addEventListener('pointerdown', event => pointerDrag(event, pane, tile, head));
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
  document.querySelector('[data-action="retile"]').disabled = !Object.keys(workspace().layout).length;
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
  if (!grid.querySelector('.tile')) {
    const empty = document.createElement('div'); empty.className = 'empty-state';
    const target = workspace();
    const heading = document.createElement('h2'); heading.textContent = `Add a pane to "${target.name}"`;
    const hint = document.createElement('p'); hint.textContent = 'Pick a pane to start, or drag an existing pane onto this tab';
    const choices = document.createElement('div'); choices.className = 'empty-choices';
    for (const choice of paneChoices(state)) {
      const card = document.createElement('button'); card.type = 'button'; card.className = 'agent-card';
      card.dataset.tooltip = `Add ${choice.label}`;
      card.append(choice.kind === 'agent' ? agentBadge(choice.id) : svgIcon('custom'), document.createTextNode(choice.label));
      card.addEventListener('click', () => document.dispatchEvent(new CustomEvent('termgrid:add-pane', { detail: choice.kind === 'agent' ? { kind: 'agent', role: choice.id } : choice.kind === 'other' ? { kind: 'other' } : { kind: 'shell', shell: choice.id } })));
      choices.append(card);
    }
    empty.append(heading, hint, choices);
    if (state.settings.workspaces.length > 1) {
      const cancel = document.createElement('button'); cancel.type = 'button'; cancel.className = 'empty-cancel';
      cancel.textContent = 'Cancel'; cancel.dataset.tooltip = 'Close empty tab';
      cancel.addEventListener('click', () => closeWorkspace(target));
      empty.append(cancel);
    }
    grid.append(empty);
  }
  renderPositions();
  requestAnimationFrame(fitAll);
}

async function start() {
  state = await transport.bootstrap();
  // Drop the old preference on the next save while keeping saved pane positions.
  delete state.settings.preset;
  if (!state.settings.workspaces.length) {
    const ids = state.panes.map(p => p.id);
    const initialLayout = paneIds => autoRetile(Object.fromEntries(paneIds.map(id => [id, { x: 0, y: 0 }])));
    state.settings.workspaces = state.profile === 'generic' ? [
      { id: crypto.randomUUID(), name: 'Workspace', layout: {} },
    ] : [
      { id: crypto.randomUUID(), name: 'Team A', layout: initialLayout(ids.slice(0, 4)) },
      { id: crypto.randomUUID(), name: 'Team B', layout: initialLayout(ids.slice(4, 8)) },
    ];
  }
  for (const space of state.settings.workspaces) if (!space.id) space.id = crypto.randomUUID();
  const savedIndex = state.settings.workspaces.findIndex(space => space.id === state.settings.activeWorkspaceId);
  selected = Math.max(0, savedIndex);
  savedSettings = structuredClone(state.settings);
  const mode = state.settings.theme || 'system';
  applyTheme(mode);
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
  if (state.notice) showNotice(`${state.notice} (E_STARTUP)`);
  if (state.panes.some(pane => pane.status === 'starting')) pollStartingPanes();
}

async function pollStartingPanes() {
  try {
    const latest = await transport.bootstrap();
    for (const pane of state.panes) {
      if (pane.status !== 'starting') continue;
      const fresh = latest.panes.find(item => item.id === pane.id);
      if (!fresh || fresh.status === 'starting') continue;
      Object.assign(pane, fresh);
      const oldTile = tiles.get(pane.id);
      const visible = oldTile && grid.contains(oldTile);
      const entry = terminals.get(pane.id);
      if (entry) { entry.stop(); entry.term.dispose(); terminals.delete(pane.id); }
      oldTile?.remove(); tiles.delete(pane.id);
      if (visible) {
        tileFor(pane);
        tiles.get(pane.id).classList.toggle('maximized', workspace().maximized === pane.id);
        renderPositions(); requestAnimationFrame(fitAll);
      }
      updateTabs();
    }
  } catch { /* Retry while startup is in progress; heartbeat reports disconnection. */ }
  if (state.panes.some(pane => pane.status === 'starting')) setTimeout(pollStartingPanes, 500);
}

new ResizeObserver(() => fitAll()).observe(grid);

function retile() {
  if (!Object.keys(workspace().layout).length) return;
  const space = workspace(), before = structuredClone(space.layout), maximized = space.maximized;
  space.layout = autoRetile(space.layout);
  space.maximized = null;
  const after = JSON.stringify(space.layout);
  scheduleSave(); render();
  showNotice(`Retiled ${Object.keys(space.layout).length} panes`);
  const undo = notice.querySelector('.notice-undo');
  undo.hidden = false;
  undo.onclick = () => {
    if (JSON.stringify(space.layout) !== after || space.maximized || !state.settings.workspaces.includes(space)) {
      showNotice('Layout changed; undo is no longer available.'); return;
    }
    space.layout = before; space.maximized = maximized;
    scheduleSave(); render(); notice.hidden = true; clearTimeout(noticeTimer);
  };
}
document.querySelector('[data-action="retile"]').addEventListener('click', retile);
document.addEventListener('keydown', event => {
  if (event.altKey && event.shiftKey && !event.ctrlKey && !event.metaKey && event.code === 'KeyR' && !dialog.open && !paneLayoutPending) {
    event.preventDefault(); event.stopPropagation();
    if (!event.repeat) retile();
  }
}, true);

document.querySelector('[data-action="add-workspace"]').addEventListener('click', () => {
  if (dialog.open) return;
  dialog.querySelector('.dialog-title').textContent = 'New workspace';
  const body = dialog.querySelector('.dialog-body'); body.replaceChildren(); body.className = 'dialog-body agent-fields';
  const label = document.createElement('label'); label.textContent = 'Workspace name';
  const name = document.createElement('input'); name.setAttribute('aria-label', 'Workspace name'); name.maxLength = 40; name.required = true;
  label.append(name); body.append(label);
  const heading = document.createElement('span'); heading.textContent = 'Choose a pane to start'; body.append(heading);
  const picker = document.createElement('div'); picker.className = 'empty-choices';
  const actions = dialog.querySelector('.dialog-actions'); actions.hidden = true;
  let next = null;
  for (const choice of paneChoices(state)) {
    const label = choice.kind === 'shell' && choice.id === 'cmd' ? 'Cmd' : choice.label;
    const card = document.createElement('button'); card.type = 'button'; card.className = 'agent-card';
    card.dataset.tooltip = `Add ${label}`; card.setAttribute('aria-label', `Add ${label}`);
    card.append(choice.kind === 'agent' ? agentBadge(choice.id) : svgIcon('custom'), document.createTextNode(label));
    card.addEventListener('click', () => {
      if (!name.value.trim()) { name.setCustomValidity('Enter a workspace name.'); name.reportValidity(); return; }
      const target = { id: crypto.randomUUID(), name: name.value.trim(), layout: {} };
      const preselected = choice.kind === 'agent' ? { kind: 'agent', role: choice.id } : choice.kind === 'other' ? { kind: 'other' } : { kind: 'shell', shell: choice.id };
      next = { preselected, target }; dialog.close();
    });
    picker.append(card);
  }
  name.addEventListener('input', () => name.setCustomValidity(''));
  picker.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
    const cards = [...picker.querySelectorAll('button')];
    const index = cards.indexOf(document.activeElement);
    if (index < 0 || !cards.length) return;
    event.preventDefault();
    const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
    cards[(index + step + cards.length) % cards.length].focus();
  });
  name.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing) return;
    event.preventDefault();
    if (!name.value.trim()) { name.setCustomValidity('Enter a workspace name.'); name.reportValidity(); return; }
    picker.querySelector('button')?.focus();
  });
  body.append(picker);
  dialog.addEventListener('close', () => {
    actions.hidden = false; body.className = 'dialog-body';
    if (next) openAddPane(next.preselected, next.target);
  }, { once: true });
  dialog.showModal(); name.focus();
});
document.querySelector('[data-action="theme"]').addEventListener('click', () => {
  applyTheme(({ system: 'light', light: 'dark', dark: 'system' })[state.settings.theme] || 'system');
  scheduleSave();
});
async function openAddPane(preselected = null, newWorkspace = null) {
  if (dialog.open) return;
  const currentWorkspace = workspace();
  const targetWorkspace = newWorkspace || currentWorkspace;
  if (!mockMode) {
    try {
      const latest = await transport.bootstrap();
      if (dialog.open || workspace() !== currentWorkspace) return;
      state.shells = latest.shells || [];
      for (const pane of latest.panes || []) {
        const current = state.panes.find(item => item.id === pane.id);
        if (current) Object.assign(current, pane);
        else state.panes.push(pane);
      }
    } catch {
      showNotice('Could not refresh open panes. Try again. (E_PANE_REFRESH)');
      return;
    }
  }
  const choices = paneChoices(state);
  if (preselected?.kind === 'other') {
    if (choices.some(choice => choice.kind === 'other')) shellDialog(targetWorkspace, null, 'cmd', true);
    else showNotice('Command Prompt is no longer available.');
    return;
  }
  if (preselected?.kind === 'shell') {
    const match = choices.find(choice => choice.kind === 'shell' && choice.id === preselected.shell);
    if (match) shellDialog(targetWorkspace, null, match.id);
    else showNotice('That shell is no longer available. Open the picker to see current choices.');
    return;
  }
  const createAgent = () => {
    dialog.querySelector('.dialog-title').textContent = 'Add pane';
    const body = dialog.querySelector('.dialog-body'); body.replaceChildren(); body.className = 'dialog-body agent-fields';
    const workspaceLabel = document.createElement('span'); workspaceLabel.className = 'agent-workspace'; workspaceLabel.textContent = targetWorkspace.name;
    const choicesRow = document.createElement('div'); choicesRow.className = 'pane-picker';
    const picker = document.createElement('div'); picker.className = 'agent-picker'; picker.setAttribute('role', 'radiogroup'); picker.setAttribute('aria-label', 'Agent type');
    const options = choices.filter(choice => choice.kind === 'agent').map(choice => [choice.id, choice.label]);
    let selectedRole = options[0], edited = false;
    const nameLabel = document.createElement('label'); nameLabel.textContent = 'Name';
    const name = document.createElement('input'); name.setAttribute('aria-label', 'Agent name'); name.required = true; name.maxLength = MAX_AGENT_NAME;
    const preview = document.createElement('small'); preview.className = 'agent-preview';
    const error = document.createElement('small'); error.className = 'agent-error'; error.setAttribute('role', 'status');
    const confirm = dialog.querySelector('[value="confirm"]'); confirm.textContent = 'Create & start';
    const existingNames = new Set(state.panes.map(p => p.agentName?.toLowerCase()).filter(Boolean));
    function validate() {
      const value = name.value;
      const identity = value.toLowerCase();
      preview.textContent = value ? `Chat identity: @${identity}` : 'Chat identity: —';
      let message = '';
      if (!value) message = 'Enter a name.';
      else if (value.length > MAX_AGENT_NAME || !/^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?$/.test(value)) message = 'Use letters, digits and internal hyphens.';
      else if (['system', 'user'].includes(identity) || existingNames.has(identity) || state.panes.some(p => p.id.toLowerCase() === `agent-${identity}`)) message = 'That name is unavailable.';
      error.textContent = message; confirm.disabled = Boolean(message);
    }
    function suggest() {
      name.value = suggestAgentName(state.panes, selectedRole[0], targetWorkspace.name); validate();
    }
    function select(index, focus = false) {
      selectedRole = options[index];
      [...picker.children].forEach((card, i) => { card.setAttribute('aria-checked', String(i === index)); card.tabIndex = i === index ? 0 : -1; });
      if (!edited) suggest();
      if (focus) picker.children[index].focus();
    }
    options.forEach(([value, label], index) => {
      const card = document.createElement('button'); card.type = 'button'; card.className = 'agent-card'; card.setAttribute('role', 'radio');
      card.setAttribute('aria-label', label); card.dataset.tooltip = `Create a new ${label} agent pane`;
      card.append(agentBadge(value), document.createTextNode(label)); card.addEventListener('click', () => select(index));
      card.addEventListener('keydown', event => { if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) { event.preventDefault(); select((index + (['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1) + options.length) % options.length, true); } });
      picker.append(card);
    });
    const shellChoices = choices.filter(choice => choice.kind === 'shell');
    if (shellChoices.length) {
      const shellPicker = document.createElement('div'); shellPicker.className = 'shell-picker';
      for (const choice of shellChoices) {
        const card = document.createElement('button'); card.type = 'button'; card.className = 'agent-card';
        card.setAttribute('aria-label', `Create ${choice.label} pane`); card.dataset.tooltip = choice.kind === 'other' ? 'Start a custom command' : `Start a new ${choice.label} session`;
        const glyph = document.createElement('span'); glyph.className = 'agent-badge'; glyph.dataset.role = 'shell'; glyph.append(svgIcon('terminal'));
        card.append(glyph, document.createTextNode(choice.label)); card.addEventListener('click', () => dialog.close(choice.kind === 'other' ? 'other' : `shell:${choice.id}`));
        shellPicker.append(card);
      }
      choicesRow.append(shellPicker);
    }
    choicesRow.append(picker);
    const otherChoice = choices.find(choice => choice.kind === 'other');
    if (otherChoice) {
      const card = document.createElement('button'); card.type = 'button'; card.className = 'agent-card';
      card.setAttribute('aria-label', `Create ${otherChoice.label} pane`); card.dataset.tooltip = 'Start a custom command';
      const glyph = document.createElement('span'); glyph.className = 'agent-badge'; glyph.dataset.role = 'shell'; glyph.append(svgIcon('terminal'));
      card.append(glyph, document.createTextNode(otherChoice.label)); card.addEventListener('click', () => dialog.close('other'));
      choicesRow.append(card);
    }
    name.addEventListener('input', () => { edited = true; validate(); });
    name.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.isComposing) return;
      event.preventDefault();
      if (!confirm.disabled) dialog.querySelector('form').requestSubmit(confirm);
    });
    nameLabel.append(name); body.append(workspaceLabel, choicesRow, nameLabel, preview, error);
    const initial = options.findIndex(option => option[0] === preselected?.role);
    if (options.length) select(initial >= 0 ? initial : 0);
    else { nameLabel.hidden = true; preview.hidden = true; error.hidden = true; confirm.hidden = true; }
    dialog.returnValue = '';
    dialog.addEventListener('close', async () => {
      const result = dialog.returnValue; confirm.textContent = 'Confirm'; confirm.disabled = false; confirm.hidden = false; body.className = 'dialog-body';
      try {
        if (result === 'other') { shellDialog(targetWorkspace, null, 'cmd', true); return; }
        if (result.startsWith('shell:')) { shellDialog(targetWorkspace, null, result.slice(6)); return; }
        if (result !== 'confirm') return;
        if (state.revision !== undefined) {
          await addCatalogPane(targetWorkspace, { template: selectedRole[0], name: name.value });
          return;
        }
        const created = await transport.createPane(selectedRole[0], name.value);
        const pane = created.pane; state.panes.push(pane);
        const started = await transport.action(pane.id, 'start');
        if (started?.pane) Object.assign(pane, started.pane); else pane.status = 'running';
        addPaneToWorkspace(targetWorkspace, pane.id);
        activateNewWorkspace(targetWorkspace); scheduleSave(); render();
      } catch (error) { showNotice(error.message || 'Could not add pane. Try again. (E_PANE_CREATE)'); }
    }, { once: true });
    dialog.showModal();
  };
  createAgent();
}
document.querySelector('[data-action="add-pane"]').addEventListener('click', () => openAddPane());
document.addEventListener('termgrid:add-pane', event => openAddPane(event.detail));
document.querySelector('[data-action="settings"]').addEventListener('click', () => {
  dialog.querySelector('.dialog-title').textContent = 'Settings';
  dialog.querySelector('.dialog-title').prepend(svgIcon('settings'));
  const body = dialog.querySelector('.dialog-body'); body.replaceChildren(); body.classList.add('settings-fields');
  dialog.classList.add('settings-dialog');
  const target = workspace();
  let selectedTheme = state.settings.theme || 'system';
  const close = button('Close settings', 'close', () => dialog.close('cancel'));
  close.classList.add('settings-close'); dialog.querySelector('.dialog-title').after(close);
  const form = dialog.querySelector('form');
  form.noValidate = true;
  const save = form.querySelector('[value="confirm"]'); save.textContent = 'Save'; save.classList.add('settings-save');
  body.innerHTML = `
    <div class="settings-tabs" role="tablist" aria-label="Settings sections"></div>
    <section class="settings-section" data-section="appearance" role="tabpanel" aria-label="Appearance">
      <div class="settings-section-head"><strong>Appearance</strong><small>Applies globally</small></div>
      <div class="settings-row"><div><strong>Theme</strong><small>System, Day, or Night mode</small></div><div class="settings-themes" role="group" aria-label="Theme"></div></div>
      <div class="settings-row"><label for="settings-palette"><strong>Terminal palette</strong></label><select id="settings-palette" aria-label="Terminal palette"><option value="dark-slate">Dark slate</option><option value="match-app">Match app</option><option value="high-contrast">High contrast</option><option value="light">Light</option></select></div>
      <div class="settings-font-row"><label for="settings-family"><strong>Font family</strong><select id="settings-family" aria-label="Terminal font family"></select></label>
        <div><label for="settings-font"><strong>Font size</strong></label><div class="settings-stepper"><button type="button" data-adjust="-1" aria-label="Decrease font size" data-tooltip="Decrease font size">−</button><span><input id="settings-font" aria-label="Terminal font size" type="number" min="10" max="32" step="1" required> px</span><button type="button" data-adjust="1" aria-label="Increase font size" data-tooltip="Increase font size">+</button></div></div></div>
      <div class="settings-preview" aria-live="polite"></div>
      <div class="settings-row"><strong>Cursor style</strong><div class="settings-cursors" role="group" aria-label="Cursor style"></div></div>
      <div class="settings-row"><label for="settings-blink"><strong>Cursor blink</strong></label><label class="settings-switch"><input id="settings-blink" type="checkbox" role="switch" aria-label="Cursor blink"><span aria-hidden="true"></span></label></div>
    </section>
    <section class="settings-section" data-section="terminal" role="tabpanel" aria-label="Terminal" hidden>
      <div class="settings-section-head"><strong>Terminal</strong></div>
      <div class="settings-row settings-scroll-row"><div><label for="settings-scrollback"><strong>Scrollback</strong></label><small>Lines kept per terminal</small></div><div class="settings-scroll-controls"><div class="settings-presets" role="group" aria-label="Scrollback presets"></div><button type="button" class="settings-custom" aria-controls="settings-scrollback" data-tooltip="Enter a custom scrollback value">Custom…</button><input id="settings-scrollback" aria-label="Terminal scrollback" type="number" min="100" max="100000" step="1" required></div></div>
      <div class="settings-row"><div><label for="settings-copy"><strong>Copy on selection</strong></label><small>Automatically copy highlighted terminal text</small></div><label class="settings-switch"><input id="settings-copy" type="checkbox" role="switch" aria-label="Copy on selection"><span aria-hidden="true"></span></label></div>
      <div class="settings-row"><div><label for="settings-paste-guard"><strong>Multi-line paste guard</strong></label><small>Confirm before pasting multiple lines</small></div><label class="settings-switch"><input id="settings-paste-guard" type="checkbox" role="switch" aria-label="Multi-line paste guard"><span aria-hidden="true"></span></label></div>
      <div class="settings-row"><label for="settings-right-click"><strong>Right-click</strong></label><select id="settings-right-click" aria-label="Right-click"><option value="menu">Menu</option><option value="paste">Paste</option></select></div>
      <div class="settings-row"><strong>Attention alert</strong><div class="settings-alerts" role="group" aria-label="Attention alert"></div></div>
    </section>
    <section class="settings-section" data-section="behavior" role="tabpanel" aria-label="Behavior" hidden>
      <div class="settings-section-head"><strong>Behavior</strong></div>
      <div class="settings-row"><div><label for="settings-exit"><strong>Confirm before closing</strong></label><small>Prompt when any agent pane is open</small></div><label class="settings-switch"><input id="settings-exit" type="checkbox" role="switch" aria-label="Confirm before closing"><span aria-hidden="true"></span></label></div>
    </section>
    <section class="settings-section" data-section="shortcuts" role="tabpanel" aria-label="Shortcuts" hidden>
      <div class="settings-section-head"><strong>Shortcuts</strong></div>
      <dl class="settings-shortcuts"><dt><kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>R</kbd></dt><dd>Retile panes</dd><dt><kbd>Alt</kbd> + <kbd>Arrow</kbd></dt><dd>Move focused pane</dd><dt><kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>Arrow</kbd></dt><dd>Resize focused pane</dd><dt><kbd>F</kbd></dt><dd>Maximize or restore focused pane</dd><dt><kbd>Esc</kbd></dt><dd>Close dialog or restore maximized pane</dd></dl>
    </section>
    <div class="settings-utility-status" role="status" aria-live="polite"></div>
    <div class="settings-reset-confirm" hidden><span>Reset all settings to defaults?</span><button type="button" class="settings-reset-cancel">Cancel</button><button type="button" class="settings-reset-accept">Reset</button></div>
    `;
  const actions = dialog.querySelector('.dialog-actions');
  const utilities = document.createElement('div'); utilities.className = 'settings-utilities';
  const file = document.createElement('input'); file.type = 'file'; file.accept = '.json,application/json'; file.hidden = true; body.append(file);
  const utilityStatus = body.querySelector('.settings-utility-status');
  const resetConfirm = body.querySelector('.settings-reset-confirm');
  let settingsActive = true;
  const reset = button('Reset to defaults', 'reset', () => { resetConfirm.hidden = false; body.querySelector('.settings-reset-cancel').focus(); });
  const exportButton = button('Export saved settings', 'export', () => {
    const data = { version: 1, preferences: preferences({ ...state.settingsDefaults, ...state.settings }) };
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a'); link.href = url; link.download = 'termgrid-settings.json'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  const importButton = button('Import settings', 'import', () => file.click());
  utilities.append(reset, exportButton, importButton); actions.prepend(utilities);
  function applyPreferences(values) {
    Object.assign(state.settings, values);
    for (const entry of terminals.values()) { entry.term.options.scrollback = state.settings.scrollback || 5000; }
    applyTheme(state.settings.theme || 'system'); scheduleSave(); updateTabs(); requestAnimationFrame(fitAll);
    dialog.close('cancel');
  }
  body.querySelector('.settings-reset-cancel').addEventListener('click', () => { resetConfirm.hidden = true; reset.focus(); });
  body.querySelector('.settings-reset-accept').addEventListener('click', () => {
    try { applyPreferences(validatePreferences({ version: 1, preferences: preferences(state.settingsDefaults || {}) })); }
    catch (error) { utilityStatus.textContent = error.message; }
  });
  file.addEventListener('change', async () => {
    const selected = file.files[0]; if (!selected) return;
    try {
      if (selected.size > 65536) throw new Error('Settings file is too large.');
      const values = validatePreferences(JSON.parse(await selected.text()));
      if (!settingsActive) return;
      applyPreferences(values);
    } catch (error) { utilityStatus.textContent = error instanceof SyntaxError ? 'Settings file is not valid JSON.' : error.message; }
    finally { file.value = ''; }
  });
  const tabs = body.querySelector('.settings-tabs');
  const sections = [...body.querySelectorAll('[data-section]')];
  function selectSection(index, focus = false) {
    sections.forEach((section, i) => { section.hidden = i !== index; });
    [...tabs.children].forEach((tab, i) => { tab.setAttribute('aria-selected', String(i === index)); tab.tabIndex = i === index ? 0 : -1; });
    if (focus) tabs.children[index].focus();
  }
  for (const [index, [label, icon]] of [['Appearance', 'theme'], ['Terminal', 'terminal'], ['Behavior', 'behavior'], ['Shortcuts', 'keyboard']].entries()) {
    const tab = document.createElement('button'); tab.type = 'button'; tab.setAttribute('role', 'tab'); tab.setAttribute('aria-label', label); tab.dataset.tooltip = label;
    tab.append(svgIcon(icon)); tab.addEventListener('click', () => selectSection(index));
    tab.addEventListener('keydown', event => { if (['ArrowLeft', 'ArrowRight'].includes(event.key)) { event.preventDefault(); selectSection((index + (event.key === 'ArrowRight' ? 1 : -1) + sections.length) % sections.length, true); } });
    tabs.append(tab);
  }
  selectSection(0);
  const font = body.querySelector('#settings-font'); font.value = state.settings.fontSize || 14;
  const family = body.querySelector('#settings-family');
  for (const value of terminalFonts) family.add(new Option(value, value));
  family.value = terminalFonts.includes(state.settings.fontFamily) ? state.settings.fontFamily : 'Consolas';
  const palette = body.querySelector('#settings-palette'); palette.value = ['dark-slate', 'match-app', 'high-contrast', 'light'].includes(state.settings.terminalPalette) ? state.settings.terminalPalette : 'dark-slate';
  const blink = body.querySelector('#settings-blink'); blink.checked = state.settings.cursorBlink !== false;
  let cursorStyle = ['block', 'bar', 'underline'].includes(state.settings.cursorStyle) ? state.settings.cursorStyle : 'block';
  const cursors = body.querySelector('.settings-cursors');
  for (const [value, glyph] of [['block', '▮'], ['bar', '│'], ['underline', '▁']]) {
    const control = document.createElement('button'); control.type = 'button'; control.textContent = glyph; control.setAttribute('aria-label', `${value} cursor`); control.dataset.tooltip = `${value} cursor`;
    control.addEventListener('click', () => { cursorStyle = value; updateCursors(); }); cursors.append(control);
  }
  function updateCursors() { [...cursors.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['block', 'bar', 'underline'][i] === cursorStyle))); }
  updateCursors();
  const scrollback = body.querySelector('#settings-scrollback'); scrollback.value = state.settings.scrollback || 5000;
  const copyOnSelection = body.querySelector('#settings-copy'); copyOnSelection.checked = state.settings.copyOnSelection === true;
  const pasteGuard = body.querySelector('#settings-paste-guard'); pasteGuard.checked = state.settings.multilinePasteGuard === true;
  const rightClick = body.querySelector('#settings-right-click'); rightClick.value = state.settings.rightClick === 'paste' ? 'paste' : 'menu';
  let attention = ['mute', 'visual', 'bell'].includes(state.settings.attentionAlert) ? state.settings.attentionAlert : 'mute';
  const alerts = body.querySelector('.settings-alerts');
  for (const value of ['mute', 'visual', 'bell']) {
    const control = document.createElement('button'); control.type = 'button'; control.append(svgIcon(value)); control.setAttribute('aria-label', `${value} attention alert`); control.dataset.tooltip = `${value} attention alert`;
    control.addEventListener('click', () => { attention = value; updateAlerts(); }); alerts.append(control);
  }
  function updateAlerts() { [...alerts.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['mute', 'visual', 'bell'][i] === attention))); }
  updateAlerts();
  const exitConfirm = body.querySelector('#settings-exit'); exitConfirm.checked = state.settings.confirmExit !== false;
  const preview = body.querySelector('.settings-preview');
  const examplePane = state.panes.find(pane => target?.layout?.[pane.id]);
  function updatePreview() { preview.textContent = `› ${examplePane ? paneName(examplePane) : 'Terminal'} — ready (${font.value || '–'}px preview)`; preview.style.fontSize = `${Math.max(10, Math.min(32, Number(font.value) || 14))}px`; preview.style.fontFamily = `${family.value}, monospace`; }
  font.addEventListener('input', updatePreview); family.addEventListener('change', updatePreview); updatePreview();
  for (const step of body.querySelectorAll('[data-adjust]')) step.addEventListener('click', () => {
    const next = Math.max(10, Math.min(32, (Number(font.value) || 14) + Number(step.dataset.adjust)));
    font.value = next; updatePreview();
  });
  const themes = body.querySelector('.settings-themes');
  for (const [mode, icon, label] of [['system', '◐', 'System'], ['light', '☀', 'Day'], ['dark', '☾', 'Night']]) {
    const control = document.createElement('button'); control.type = 'button'; control.textContent = icon;
    control.setAttribute('aria-label', `${label} theme`); control.dataset.tooltip = `${label} theme`;
    control.addEventListener('click', () => { selectedTheme = mode; updateThemes(); }); themes.append(control);
  }
  function updateThemes() { [...themes.children].forEach((control, i) => control.setAttribute('aria-pressed', String(['system', 'light', 'dark'][i] === selectedTheme))); }
  updateThemes();
  const presets = body.querySelector('.settings-presets');
  const scrollbackPresets = [2000, 5000, 10000, 25000];
  const custom = body.querySelector('.settings-custom');
  function showCustom(show) { scrollback.hidden = !show; custom.setAttribute('aria-expanded', String(show)); }
  custom.addEventListener('click', () => { showCustom(true); scrollback.focus(); scrollback.select(); });
  for (const value of scrollbackPresets) {
    const chip = document.createElement('button'); chip.type = 'button'; chip.textContent = `${value / 1000}k`;
    chip.setAttribute('aria-label', `${value} lines of scrollback`); chip.dataset.tooltip = `${value} lines of scrollback`;
    chip.addEventListener('click', () => { scrollback.value = value; showCustom(false); updatePresets(); }); presets.append(chip);
  }
  function updatePresets() { [...presets.children].forEach((chip, i) => chip.setAttribute('aria-pressed', String(Number(scrollback.value) === scrollbackPresets[i]))); }
  scrollback.addEventListener('input', updatePresets); showCustom(!scrollbackPresets.includes(Number(scrollback.value))); updatePresets();
  dialog.returnValue = '';
  const validate = event => {
    if (event.submitter?.value === 'confirm') {
      if (!font.checkValidity()) { selectSection(0); font.reportValidity(); event.preventDefault(); }
      else if (!scrollback.checkValidity()) { selectSection(1); showCustom(true); scrollback.reportValidity(); event.preventDefault(); }
    }
  };
  form.addEventListener('submit', validate);
  dialog.addEventListener('close', () => {
    settingsActive = false; form.removeEventListener('submit', validate); form.noValidate = false; body.classList.remove('settings-fields'); dialog.classList.remove('settings-dialog'); close.remove(); utilities.remove(); save.textContent = 'Confirm'; save.classList.remove('settings-save');
    if (dialog.returnValue !== 'confirm') return;
    state.settings.fontSize = Number(font.value); state.settings.scrollback = Number(scrollback.value);
    state.settings.fontFamily = family.value; state.settings.terminalPalette = palette.value; state.settings.cursorStyle = cursorStyle; state.settings.cursorBlink = blink.checked;
    state.settings.confirmExit = exitConfirm.checked; state.settings.copyOnSelection = copyOnSelection.checked;
    state.settings.multilinePasteGuard = pasteGuard.checked; state.settings.rightClick = rightClick.value; state.settings.attentionAlert = attention;
    for (const entry of terminals.values()) entry.term.options.scrollback = state.settings.scrollback;
    applyTheme(selectedTheme); scheduleSave(); updateTabs(); requestAnimationFrame(fitAll);
  }, { once: true });
  dialog.showModal();
});
window.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !paneLayoutPending) {
    if (workspace().maximized) toggleMaximize(workspace().maximized);
  }
});
window.addEventListener('beforeunload', event => {
  if (!mockMode && confirmExitNeeded(state?.settings, state?.panes)) {
    // Browsers use their own wording and may show this for reload as well as close.
    event.preventDefault();
    event.returnValue = '';
  }
});
start().catch(error => showNotice(`Workspace could not load: ${error.message} (E_BOOTSTRAP)`));

const tooltip = document.createElement('div'); tooltip.className = 'floating-tooltip'; tooltip.hidden = true; tooltip.setAttribute('role', 'tooltip');
document.body.append(tooltip);
let tooltipTarget = null;
function showTooltip(target) {
  tooltipTarget = target; tooltip.textContent = target.dataset.tooltip; tooltip.hidden = false;
  const anchor = target.getBoundingClientRect(); const box = tooltip.getBoundingClientRect();
  tooltip.style.left = `${Math.max(4, Math.min(innerWidth - box.width - 4, anchor.left + (anchor.width - box.width) / 2))}px`;
  tooltip.style.top = `${anchor.bottom + box.height + 5 <= innerHeight ? anchor.bottom + 5 : Math.max(4, anchor.top - box.height - 5)}px`;
}
function hideTooltip() { tooltip.hidden = true; tooltipTarget = null; }
document.addEventListener('pointerover', event => { const target = event.target.closest('[data-tooltip]'); if (target) showTooltip(target); });
document.addEventListener('pointerout', event => { if (tooltipTarget && !tooltipTarget.contains(event.relatedTarget)) hideTooltip(); });
document.addEventListener('focusin', event => { const target = event.target.closest('[data-tooltip]'); if (target) showTooltip(target); });
document.addEventListener('focusout', hideTooltip);
window.addEventListener('scroll', hideTooltip, true); window.addEventListener('resize', hideTooltip);
