// Workspace UI with an optional disposable mock transport.
import { MockTransport } from './mock.js';
import { managedPane } from './managed.js';
import { formatError, ServerTransport } from './transport.js';
import { DragBuffer } from './drag-buffer.js';
import { place, autoRetile, readingOrder } from './grid.js';
import { confirmExitNeeded, paneExitMessage } from './exit-confirm.js';
import { installSelectionCopy } from './selection-copy.js';
import { pasteFromClipboard } from './clipboard-paste.js';
import { startBrowserDiagnostics } from './browser-diagnostics.js';
import { button, el } from './dom.js';
import { store, workspace, layoutStyle, layoutStyles, workspaceMinimums, removePaneFromWorkspace, terminalFonts } from './workspace-store.js';
import { createDialogs } from './dialogs.js';
import { createTabBar } from './tabs.js';
import { createPointerInteractions } from './pointer.js';
import { createTileView } from './tiles.js';
import { paneChoices } from './pane-options.js';
import { checkpointTeam, openTeams } from './teams.js';

const mockMode = new URLSearchParams(location.search).get('mock') === '1';
const transport = mockMode ? new MockTransport() : new ServerTransport(showNotice, (team, notice) => {
  const saved = checkpointTeam();
  if (saved === null) return;
  location.hash = saved || (!team && !notice) ? 'teams' : '';
  location.reload();
});
const grid = document.querySelector('.grid');
const tabs = document.querySelector('.tabs');
const dialog = document.querySelector('.dialog');
const noticeStack = document.querySelector('.notice-stack');
const noticeList = noticeStack.querySelector('.notice-list');
const noticeTemplate = document.querySelector('#notice-template');
const noticeState = new WeakMap();
let editorFocus;
const terminals = new Map();
const tiles = new Map();

function updateNoticeLayer() {
  const container = dialog.open ? dialog : document.body;
  if (noticeStack.parentElement !== container) {
    if (noticeStack.matches(':popover-open')) noticeStack.hidePopover();
    container.append(noticeStack);
  }
  if (noticeList.childElementCount && !noticeStack.matches(':popover-open')) noticeStack.showPopover();
  if (!noticeList.childElementCount && noticeStack.matches(':popover-open')) noticeStack.hidePopover();
}

new MutationObserver(() => {
  if (!dialog.open) editorFocus = null;
  updateNoticeLayer();
}).observe(dialog, { attributeFilter: ['open'] });
dialog.addEventListener('focusin', event => {
  if (!noticeStack.contains(event.target)) editorFocus = event.target;
});

function showNotice(message, { kind = /\((E_[A-Z_]+|layout_conflict)\)/.test(message) ? 'error' : 'info' } = {}) {
  const notice = noticeTemplate.content.firstElementChild.cloneNode(true);
  const focus = document.activeElement;
  notice.dataset.kind = kind;
  notice.setAttribute('role', kind === 'error' ? 'alert' : 'status');
  notice.querySelector('.notice-text').textContent = formatError(message);
  notice.querySelector('.notice-close').addEventListener('click', () => dismissNotice(notice));
  let timer;
  if (kind === 'info') {
    noticeList.querySelectorAll('[data-kind="info"]').forEach(item => dismissNotice(item));
    timer = setTimeout(() => dismissNotice(notice), 5000);
  }
  noticeState.set(notice, { focus, timer });
  noticeList.append(notice);
  updateNoticeLayer();
  return notice;
}

function dismissNotice(notice, restoreEditor = false) {
  const focused = document.activeElement;
  const restore = notice.contains(focused) || restoreEditor;
  const previous = noticeState.get(notice);
  clearTimeout(previous?.timer);
  notice.remove();
  updateNoticeLayer();
  if (!restore) return;
  if (dialog.open) {
    const control = editorFocus?.isConnected && !editorFocus.disabled && !editorFocus.closest('[hidden]')
      ? editorFocus : dialog.querySelector('form [aria-invalid="true"]:not(:disabled), form input:not(:disabled)');
    (control || dialog.querySelector('form button'))?.focus();
  } else if (notice.contains(focused)) {
    const control = previous?.focus;
    if (control?.isConnected && !noticeStack.contains(control) && control !== document.body) control.focus();
    else tabs.querySelector('.tab[aria-selected="true"]')?.focus();
  }
}

window.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.isComposing) return;
  const stack = noticeList.querySelectorAll('[data-kind="error"], [data-kind="warning"]');
  const notice = stack[stack.length - 1] || event.target.closest?.('.notice');
  if (!notice && !event.repeat) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  if (notice && !event.repeat) dismissNotice(notice, true);
}, true);

const retileButton = document.querySelector('[data-action="retile"]');
const retileLabel = retileButton.getAttribute('aria-label');
const layoutGroup = document.querySelector('.layout-styles');

function selectLayoutStyle(style) {
  if (!store.state) return;
  const space = workspace();
  const savedStyle = style === 'auto-retile' ? undefined : style;
  if (savedStyle === space.layoutStyle) return;
  if (savedStyle === undefined) {
    delete space.layoutStyle;
  } else {
    space.layoutStyle = savedStyle;
  }
  renderPositions();
  scheduleFit();
  scheduleSave();
  showNotice(`${space.name} layout set to ${layoutStyles[style][0]}`);
}

const dialogs = createDialogs(dialog, {
  transport, addCatalogPane, applySavedSettings, applyTheme, paneAction,
  refreshPaneTitle: pane => tileView.refreshPaneTitle(pane),
  renderPositions, scheduleFit, scheduleSave, showNotice, terminals,
  updateTabs: () => tabBar.updateTabs(), writePaneLayout,
});
const tabBar = createTabBar(tabs, {
  confirmAction: dialogs.confirmAction, dismissNotice,
  render: () => tileView.render(), scheduleSave, showNotice,
});
const pointer = createPointerInteractions(grid, {
  changeRect, flush, render: () => tileView.render(), renderPositions,
  scheduleFit, scheduleSave, showNotice,
});
const tileView = createTileView(grid, {
  dialogs, pointer, tiles, terminals, mockMode, paneAction, toggleMaximize,
  changeRect, renderPositions, scheduleFit, scheduleSave, setupTerminal, showNotice,
  closeWorkspace: tabBar.closeWorkspace, updateTabs: tabBar.updateTabs,
});
const { render, tileFor, positionTiles, updateQuotaBadge } = tileView;
const { updateTabs } = tabBar;

const styleButtons = Object.entries(layoutStyles).map(([style, [label, description]]) => {
  const control = button(label, style, () => selectLayoutStyle(style));
  control.setAttribute('role', 'radio');
  control.dataset.tooltip = `${label} · ${description}`;
  layoutGroup.append(control);
  return control;
});
layoutGroup.after(button('Workspace minimum pane sizes', 'behavior', dialogs.openWorkspaceMinimums));
layoutGroup.addEventListener('keydown', event => {
  const index = styleButtons.indexOf(event.target);
  if (index < 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const last = styleButtons.length - 1;
  const next = { ArrowLeft: (index + last) % styleButtons.length, ArrowRight: (index + 1) % styleButtons.length,
    Home: 0, End: last }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  styleButtons[next].click();
  styleButtons[next].focus();
});

function scheduleSave() {
  const settings = structuredClone(store.state.settings);
  const generation = store.settingsGeneration;
  writeLayout(revision => generation === store.settingsGeneration ? transport.saveSettings(settings, revision) : null, settings).catch(error => {
    if (generation !== store.settingsGeneration) return;
    store.settingsGeneration += 1;
    applySavedSettings(store.savedSettings, workspace().id);
    showNotice(formatError('Settings could not be applied:', error.message, '(E_SETTINGS_SAVE)'));
  });
}

function applySavedSettings(settings, workspaceId = settings.activeWorkspaceId) {
  store.state.settings = structuredClone(settings);
  const requested = store.state.settings.workspaces.findIndex(space => space.id === workspaceId);
  const saved = store.state.settings.workspaces.findIndex(space => space.id === settings.activeWorkspaceId);
  store.selected = requested >= 0 ? requested : Math.max(0, saved);
  store.state.settings.activeWorkspaceId = workspace().id;
  store.revealedWorkspaceId = null;
  store.editingWorkspaceId = null;
  applyTheme(store.state.settings.theme || 'system');
  for (const entry of terminals.values()) entry.term.options.scrollback = store.state.settings.scrollback || 5000;
  render();
}

function writeLayout(write, settings) {
  const operation = store.layoutWrites.then(async () => {
    if (store.layoutConflict) throw store.layoutConflict;
    try {
      const result = await write(store.state.revision);
      if (result?.revision !== undefined) store.state.revision = result.revision;
      if (result?.catalog) store.state.catalog = result.catalog;
      if (result && (result.settings || settings)) store.savedSettings = structuredClone(result.settings || settings);
      return result;
    } catch (error) {
      if (error.code === 'layout_conflict') store.layoutConflict = error;
      throw error;
    }
  });
  store.layoutWrites = operation.catch(() => {});
  return operation;
}

async function writePaneLayout(write, apply) {
  const header = document.querySelector('.topbar');
  const generation = store.settingsGeneration;
  store.paneLayoutPending = header.inert = grid.inert = true;
  try {
    await writeLayout(async revision => {
      if (generation !== store.settingsGeneration) throw new Error('The previous layout edit could not be applied. Try again. (E_SETTINGS_SAVE)');
      return write(revision);
    }).then(apply);
  } finally {
    store.paneLayoutPending = header.inert = grid.inert = false;
  }
}

async function addCatalogPane(target, options, startNow) {
  const isNewWorkspace = !store.state.settings.workspaces.some(space => space.id === target.id);
  const request = { ...options, workspaceId: target.id };
  if (isNewWorkspace) request.workspaceName = target.name;
  await writePaneLayout(revision => transport.createLayoutPane(request, revision), async created => {
    const pane = created.pane;
    try {
      if (startNow) {
        const started = await transport.action(pane.id, 'start');
        Object.assign(pane, started?.pane || { status: 'running' });
      }
    } catch (error) {
      showNotice(error.message, { kind: 'error' });
    } finally {
      store.state.panes.push(pane);
      applySavedSettings(created.settings, target.id);
    }
  });
}

function applyTheme(mode) {
  store.state.settings.theme = mode;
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
function terminalTheme() {
  const palette = store.state.settings.terminalPalette;
  const key = palette === 'match-app' ? (document.documentElement.dataset.theme === 'day' ? 'light' : 'dark-slate') : palette;
  return Object.hasOwn(terminalPalettes, key) ? terminalPalettes[key] : terminalPalettes['dark-slate'];
}
function applyTerminalAppearance(term) {
  const theme = terminalTheme();
  term.options.theme = theme;
  term.options.fontFamily = `${terminalFonts.includes(store.state.settings.fontFamily) ? store.state.settings.fontFamily : 'Consolas'}, monospace`;
  term.options.fontSize = store.state.settings.fontSize || 14;
  term.options.cursorStyle = ['block', 'bar', 'underline'].includes(store.state.settings.cursorStyle) ? store.state.settings.cursorStyle : 'block';
  term.options.cursorBlink = store.state.settings.cursorBlink !== false;
  term.element?.parentElement?.style.setProperty('--terminal-background', theme.background);
}

function renderPositions() {
  const space = workspace(), style = layoutStyle(space);
  const fixed = style !== 'auto-retile';
  const ordered = fixed ? readingOrder(space.layout) : [];
  const slots = new Map(ordered.map((id, index) => [id, index + 1]));
  const minimum = style === 'columns' ? 'minColumnWidthPx' : 'minRowHeightPx';
  const previousStyle = grid.dataset.layoutStyle;
  if (fixed) {
    grid.dataset.layoutStyle = style;
    grid.style.setProperty('--slot-count', Math.max(1, ordered.length));
    const minPx = ordered.length ? space[minimum] ?? workspaceMinimums[minimum].defaultPx : 0;
    grid.style.setProperty('--slot-min', `${minPx}px`);
  } else {
    delete grid.dataset.layoutStyle;
  }
  if (grid.dataset.layoutStyle !== previousStyle) grid.scrollTo(0, 0);
  const activeIndex = Object.keys(layoutStyles).indexOf(style);
  styleButtons.forEach((control, index) => {
    control.setAttribute('aria-checked', String(index === activeIndex));
    control.tabIndex = index === activeIndex ? 0 : -1;
  });
  retileButton.disabled = !fixed && !Object.keys(space.layout).length;
  retileButton.setAttribute('aria-disabled', String(fixed || retileButton.disabled));
  retileButton.dataset.tooltip = fixed
    ? `Auto-retile unavailable in ${layoutStyles[style][0]} mode. Switch to Auto-retile first.`
    : retileLabel;
  positionTiles(space, style, slots);
}

function scheduleFit() {
  if (store.fitFramePending) return;
  store.fitFramePending = true;
  requestAnimationFrame(() => {
    store.fitFramePending = false;
    fitAll();
  });
}

function fitAll() {
  if (store.dragging || document.hidden || !grid.clientWidth || !grid.clientHeight) return;
  for (const [id, entry] of terminals) {
    if (!workspace().layout[id] || !entry.element.clientWidth || !entry.element.clientHeight) continue;
    try {
      entry.fit.fit();
      if (!entry.owner) continue;
      const { cols, rows } = entry.term;
      if (entry.lastResize?.[0] === cols && entry.lastResize[1] === rows) continue;
      const resize = [cols, rows];
      if (entry.socket.send(JSON.stringify({ resize }))) entry.lastResize = resize;
    } catch { /* The terminal or socket may not be ready. */ }
  }
}

function setupTerminal(pane, element) {
  const term = new Terminal({ scrollback: store.state.settings.scrollback || 5000 });
  applyTerminalAppearance(term);
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(element);
  const launchStatus = el('div', { className: 'pane-launch-status', attrs: { role: 'status', hidden: '' } });
  element.append(launchStatus);
  const updateLaunchStatus = state => {
    const program = paneChoices(store.state).find(choice => choice.id === pane.template)?.label || pane.title;
    const messages = {
      starting: 'Starting ' + program + '…',
      attaching: 'Started ' + program + ' — attaching terminal…',
      failed: pane.title + ' could not start.',
      disconnected: 'Could not attach the terminal for ' + pane.title + '.',
    };
    launchStatus.setAttribute('role', ['failed', 'disconnected'].includes(state) ? 'alert' : 'status');
    launchStatus.textContent = messages[state] || '';
    launchStatus.hidden = !messages[state];
  };
  updateLaunchStatus(pane.status === 'running' ? 'attaching' : pane.status);
  applyTerminalAppearance(term);
  const pasteText = text => {
    if (term.options.disableStdin || !text) return;
    const generation = entry.generation;
    const perform = () => { if (!term.options.disableStdin && entry.generation === generation) {
      term.focus();
      term.paste(text);
    } };
    if (store.state.settings.multilinePasteGuard === true && /[\r\n]/.test(text)) {
      if (dialog.open) {
        showNotice('Close the open dialog before pasting multiple lines.', { kind: 'warning' });
        return;
      }
      dialogs.confirmAction('Paste multiple lines?', 'This will send multiple lines to the terminal.', perform);
    } else perform();
  };
  element.addEventListener('paste', event => {
    if (pane.managedAgent) return;
    if (store.state.settings.multilinePasteGuard !== true || !/[\r\n]/.test(event.clipboardData?.getData('text/plain') || '')) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    pasteText(event.clipboardData.getData('text/plain'));
  }, true);
  element.addEventListener('mousedown', event => {
    if (pane.managedAgent) return;
    if (event.button !== 2) return;
    if (term.hasSelection()) return;
    event.stopImmediatePropagation();
    if (store.state.settings.rightClick === 'paste') event.preventDefault();
  }, true);
  element.addEventListener('contextmenu', event => {
    if (pane.managedAgent) return;
    if (term.hasSelection()) return;
    event.stopImmediatePropagation();
    if (store.state.settings.rightClick !== 'paste') return;
    event.preventDefault();
    if (term.options.disableStdin) return;
    const generation = entry.generation;
    pasteFromClipboard(term, text => {
      if (entry.generation === generation) pasteText(text);
    }, showNotice);
  }, true);
  installSelectionCopy(term, element, () => store.state.settings.copyOnSelection === true, showNotice);
  let renderer = 'dom';
  try {
    const webgl = new WebglAddon.WebglAddon();
    webgl.onContextLoss(() => {
      store.reportDiagnostics?.('webgl_context_lost');
      webgl.dispose();
      store.reportDiagnostics?.('renderer_fallback', { renderer: 'dom' });
    });
    term.loadAddon(webgl);
    renderer = 'webgl';
  } catch {
    store.reportDiagnostics?.('renderer_fallback', { renderer: 'dom' });
  }
  store.reportDiagnostics?.('renderer_selected', { renderer });
  const entry = { term, fit, element, socket: null, lastResize: null, pending: new DragBuffer(), owner: mockMode, generation: 0, replaying: false, replayEpoch: 0 };
  term.onBell(() => {
    if (entry.replaying) return;
    if (store.state.settings.attentionAlert === 'visual') {
      element.classList.remove('terminal-attention');
      void element.offsetWidth;
      element.classList.add('terminal-attention');
    } else if (store.state.settings.attentionAlert === 'bell') {
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!AudioContext) return;
        const audio = new AudioContext(), oscillator = audio.createOscillator(), gain = audio.createGain();
        oscillator.frequency.value = 880;
        gain.gain.value = 0.04;
        oscillator.connect(gain);
        gain.connect(audio.destination);
        oscillator.start();
        oscillator.stop(audio.currentTime + 0.1);
        oscillator.onended = () => audio.close();
      } catch { /* audio may be unavailable or blocked by the browser */ }
    }
  });
  // Keep replies muted until xterm has parsed the last historical write.
  entry.endReplay = epoch => {
    const generation = entry.generation;
    term.write('', () => {
      if (entry.generation === generation && entry.replayEpoch === epoch) {
        entry.replaying = false;
        if (pane.status === 'running') updateLaunchStatus('attached');
      }
    });
  };
  const managed = pane.managedAgent
    ? managedPane(element, data => entry.socket?.send(JSON.stringify(data)), showNotice) : null;
  const reflectOwnership = owner => {
    managed?.ownership(owner);
    entry.owner = owner;
    term.options.disableStdin = !owner || Boolean(managed);
    const badge = tiles.get(pane.id)?.querySelector('.read-only');
    if (badge) badge.hidden = owner;
    if (owner) scheduleFit();
    else entry.lastResize = null;
  };
  const reflectQuotaPause = state => {
    pane.quotaPause = state;
    const badge = updateQuotaBadge(pane);
    if (badge && store.tooltipTarget === badge) {
      if (badge.hidden) hideTooltip();
      else showTooltip(badge);
    }
  };
  reflectOwnership(mockMode);
  entry.stop = () => {
    managed?.disconnect();
    entry.generation += 1;
    entry.socket?.close();
    reflectOwnership(false);
  };
  entry.dispose = () => {
    fitObserver.unobserve(element);
    entry.stop();
    term.dispose();
  };
  entry.reconnect = () => {
    const generation = ++entry.generation;
    entry.lastResize = null;
    entry.socket = transport.connect(pane.id, data => {
      if (generation !== entry.generation) return;
      if (store.dragging === pane.id) {
        if (!entry.pending.push(data)) entry.stop();
      } else term.write(data);
    }, () => {
      if (generation !== entry.generation) return;
      entry.lastResize = null;
      term.reset();
      entry.quotaStateReceived = false;
      entry.replayEpoch += 1;
      entry.replaying = store.state.replayBoundary === true;
      reflectOwnership(mockMode);
      if (document.activeElement === term.textarea) entry.socket.send(JSON.stringify({ focus: true }));
      scheduleFit();
    }, code => {
      if (generation !== entry.generation) return;
      if (!launchStatus.hidden) updateLaunchStatus('disconnected');
      pane.status = 'exited';
      managed?.disconnect();
      reflectQuotaPause(null);
      updateTabs();
      const status = tiles.get(pane.id)?.querySelector('.tile-status');
      if (status) {
        status.dataset.status = 'exited';
        status.setAttribute('aria-label', 'exited');
        status.dataset.tooltip = 'exited';
      }
      term.write(paneExitMessage(code));
    }, owner => { if (generation === entry.generation) reflectOwnership(owner); }, () => {
      if (generation !== entry.generation) return;
      if (!entry.quotaStateReceived) reflectQuotaPause(null);
      if (store.dragging === pane.id) {
        if (!entry.pending.markReplayEnd(entry.replayEpoch)) entry.stop();
      } else entry.endReplay(entry.replayEpoch);
    }, () => {
      if (generation !== entry.generation) return;
      entry.lastResize = null;
      reflectQuotaPause(null);
      scheduleFit();
    }, state => {
      if (generation !== entry.generation) return;
      entry.quotaStateReceived = true;
      reflectQuotaPause(state);
    }, () => {
      if (generation === entry.generation && !launchStatus.hidden) updateLaunchStatus('disconnected');
    }, (view, result) => {
      if (generation !== entry.generation) return;
      if (view === null && result === null) managed?.disconnect();
      else managed?.receive(view, result);
    });
  };
  if (pane.status === 'running' || pane.status === 'exited') entry.reconnect();
  else entry.socket = { send() {}, close() {} };
  if (!['starting', 'failed', 'running', 'exited'].includes(pane.status)) {
    term.write('Pane is not running. Use Start in the header.');
  }
  if (!managed) {
    term.textarea.addEventListener('focus', () => entry.socket.send(JSON.stringify({ focus: true })));
    term.onData(data => {
      if (entry.owner && !entry.replaying) entry.socket.send(new TextEncoder().encode(data));
    });
  }
  terminals.set(pane.id, entry);
  fitObserver.observe(element);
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

function changeRect(id, next) {
  workspace().layout = place(workspace().layout, id, next);
  renderPositions();
  scheduleSave();
  scheduleFit();
}

function toggleMaximize(id) {
  workspace().maximized = workspace().maximized === id ? null : id;
  for (const tile of grid.querySelectorAll('.tile')) {
    tile.classList.toggle('maximized', tile.dataset.pane === workspace().maximized);
  }
  scheduleSave();
  scheduleFit();
}

function disposePaneView(id) {
  terminals.get(id)?.dispose();
  terminals.delete(id);
  tiles.get(id)?.remove();
  tiles.delete(id);
}

async function paneAction(pane, action) {
  const space = workspace();
  const result = await transport.action(pane.id, action);
  if (result?.pane) Object.assign(pane, result.pane);
  disposePaneView(pane.id);
  if (action === 'stop' && store.state.settings.workspaces.includes(space)) {
    removePaneFromWorkspace(space, pane.id);
    scheduleSave();
  }
  render();
}

async function start() {
  store.state = await transport.bootstrap();
  const savedIndex = store.state.settings.workspaces.findIndex(space => space.id === store.state.settings.activeWorkspaceId);
  store.selected = Math.max(0, savedIndex);
  store.savedSettings = structuredClone(store.state.settings);
  const mode = store.state.settings.theme || 'system';
  applyTheme(mode);
  const clientId = crypto.randomUUID();
  transport.connectPresence();
  let missedHeartbeats = 0;
  const heartbeat = () => transport.heartbeat(clientId).then(() => { missedHeartbeats = 0; }).catch(() => {
    missedHeartbeats += 1;
    if (missedHeartbeats === 5) {
      showNotice('Connection to termgrid was lost. Restart the app, then reload. (E_CONNECTION)');
    }
  });
  heartbeat();
  setInterval(heartbeat, 3000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) heartbeat();
  });
  if (!mockMode) {
    try {
      store.reportDiagnostics = startBrowserDiagnostics(report => transport.reportDiagnostics(report),
        () => Object.keys(workspace().layout).length);
    } catch { /* Diagnostics are optional at startup. */ }
  }
  render();
  if (store.state.notice) showNotice(`${store.state.notice} (E_STARTUP)`);
  if (store.state.panes.some(pane => pane.status === 'starting')) pollStartingPanes();
}

async function pollStartingPanes() {
  try {
    const latest = await transport.bootstrap();
    for (const pane of store.state.panes) {
      if (pane.status !== 'starting') continue;
      const fresh = latest.panes.find(item => item.id === pane.id);
      if (!fresh || fresh.status === 'starting') continue;
      Object.assign(pane, fresh);
      const oldTile = tiles.get(pane.id);
      const visible = oldTile && grid.contains(oldTile);
      disposePaneView(pane.id);
      if (visible) {
        tileFor(pane);
        tiles.get(pane.id).classList.toggle('maximized', workspace().maximized === pane.id);
        renderPositions();
        scheduleFit();
      }
      updateTabs();
    }
  } catch { /* Retry while startup is in progress; heartbeat reports disconnection. */ }
  if (store.state.panes.some(pane => pane.status === 'starting')) setTimeout(pollStartingPanes, 500);
}

const fitObserver = new ResizeObserver(scheduleFit);
fitObserver.observe(grid);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) scheduleFit();
});

function retile() {
  if (!store.state) return;
  if (layoutStyle() !== 'auto-retile') {
    showNotice(retileButton.dataset.tooltip);
    return;
  }
  if (!Object.keys(workspace().layout).length) return;
  const space = workspace(), before = structuredClone(space.layout), maximized = space.maximized;
  space.layout = autoRetile(space.layout);
  space.maximized = null;
  const after = JSON.stringify(space.layout);
  scheduleSave();
  render();
  const notice = showNotice(`Retiled ${Object.keys(space.layout).length} panes`);
  const undo = notice.querySelector('.notice-undo');
  undo.hidden = false;
  undo.onclick = () => {
    if (JSON.stringify(space.layout) !== after || space.maximized || !store.state.settings.workspaces.includes(space)) {
      showNotice('Layout changed; undo is no longer available.');
      return;
    }
    space.layout = before;
    space.maximized = maximized;
    scheduleSave();
    render();
    dismissNotice(notice);
  };
}
retileButton.addEventListener('click', () => {
  if (retileButton.getAttribute('aria-disabled') !== 'true') retile();
});
document.addEventListener('keydown', event => {
  if (event.altKey && event.shiftKey && !event.ctrlKey && !event.metaKey && event.code === 'KeyR' && !dialog.open && !store.paneLayoutPending) {
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) retile();
  }
}, true);

document.querySelector('[data-action="add-workspace"]').addEventListener('click', dialogs.openNewWorkspace);
document.querySelector('[data-action="theme"]').addEventListener('click', () => {
  applyTheme(({ system: 'light', light: 'dark', dark: 'system' })[store.state.settings.theme] || 'system');
  scheduleSave();
});
document.querySelector('[data-action="add-pane"]').addEventListener('click', () => dialogs.openAddPane());
document.addEventListener('termgrid:add-pane', event => dialogs.openAddPane(event.detail));
document.querySelector('[data-action="settings"]').addEventListener('click', dialogs.openSettings);
const showTeams = build => mockMode ? showNotice('Team setup requires the local TermGrid service.')
  : openTeams(transport, build).catch(error => showNotice(error.message));
document.querySelector('[data-action="teams"]').addEventListener('click', () => showTeams(false));
document.addEventListener('termgrid:build-team', () => showTeams(true));
window.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !dialog.open && !store.paneLayoutPending && store.state) {
    if (workspace().maximized) toggleMaximize(workspace().maximized);
  }
});
window.addEventListener('beforeunload', event => {
  if (!mockMode && !transport.sessionChanged && confirmExitNeeded(store.state?.settings, store.state?.panes)) {
    // Browsers use their own wording and may show this for reload as well as close.
    event.preventDefault();
    event.returnValue = '';
  }
});
start().then(()=>{
  if(location.hash==='#teams')showTeams(false);
}).catch(error => showNotice(formatError('Workspace could not load:', error.message, '(E_BOOTSTRAP)')));

const tooltip = el('div', { className: 'floating-tooltip', attrs: { hidden: '', role: 'tooltip' } });
document.body.append(tooltip);
function showTooltip(target) {
  const container = target.closest('.notice-stack, dialog[open]') || document.body;
  if (tooltip.parentElement !== container) container.append(tooltip);
  store.tooltipTarget = target;
  tooltip.textContent = target.dataset.tooltip;
  tooltip.hidden = false;
  const anchor = target.getBoundingClientRect();
  const box = tooltip.getBoundingClientRect();
  tooltip.style.left = `${Math.max(4, Math.min(innerWidth - box.width - 4, anchor.left + (anchor.width - box.width) / 2))}px`;
  tooltip.style.top = `${anchor.bottom + box.height + 5 <= innerHeight ? anchor.bottom + 5 : Math.max(4, anchor.top - box.height - 5)}px`;
}
function hideTooltip() {
  tooltip.hidden = true;
  store.tooltipTarget = null;
}
document.addEventListener('pointerover', event => {
  const target = event.target.closest('[data-tooltip]');
  if (target) showTooltip(target);
});
document.addEventListener('pointerout', event => { if (store.tooltipTarget && !store.tooltipTarget.contains(event.relatedTarget)) hideTooltip(); });
document.addEventListener('focusin', event => {
  const target = event.target.closest('[data-tooltip]');
  if (target) showTooltip(target);
});
document.addEventListener('focusout', hideTooltip);
window.addEventListener('scroll', hideTooltip, true);
window.addEventListener('resize', hideTooltip);
