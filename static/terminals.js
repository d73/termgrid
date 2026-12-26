import { managedPane } from './managed.js';
import { DragBuffer } from './drag-buffer.js';
import { installSelectionCopy } from './selection-copy.js';
import { pasteFromClipboard } from './clipboard-paste.js';
import { paneChoices } from './pane-options.js';
import { el } from './dom.js';
import { paneExitMessage } from './exit-confirm.js';
import { store, workspace, terminalFonts } from './workspace-store.js';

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
  const theme = { ...terminalTheme() };
  const element = term.element?.parentElement;
  if (element) {
    const css = getComputedStyle(element);
    const ansi = 'black red green yellow blue magenta cyan white'.split(' ');
    for (const name of ['foreground', 'background', 'selection-background', 'cursor', 'cursor-accent',
      ...ansi, ...ansi.map(color => 'bright-' + color)]) {
      const color = css.getPropertyValue('--terminal-' + name).trim();
      if (color) theme[name.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase())] = color;
    }
    element.style.setProperty('--terminal-base', theme.background);
    // The pane owns the fill. Repainting 80% on the nested xterm would yield 96%.
    term.element.style.setProperty('--terminal-base', 'transparent');
    if (css.backgroundImage !== 'none' || /^rgb\(/i.test(theme.background)) theme.background = '#00000000';
  }
  term.options.theme = theme;
  term.options.fontFamily = `${terminalFonts.includes(store.state.settings.fontFamily) ? store.state.settings.fontFamily : 'Consolas'}, monospace`;
  term.options.fontSize = store.state.settings.fontSize || 14;
  term.options.cursorStyle = ['block', 'bar', 'underline'].includes(store.state.settings.cursorStyle) ? store.state.settings.cursorStyle : 'block';
  term.options.cursorBlink = store.state.settings.cursorBlink !== false;
}

export function createTerminals(grid, {
  transport, mockMode, tiles, dialog, confirmAction, showNotice, updateQuotaBadge, updateTabs, showTooltip, hideTooltip,
}) {
  const terminals = new Map();
  function scheduleFit() {
    if (store.fitFramePending) return;
    store.fitFramePending = true;
    requestAnimationFrame(() => {
      store.fitFramePending = false;
      fitAll();
    });
  }

  function fitAll(prepareHidden = false) {
    if (store.dragging || (!prepareHidden && document.hidden) || !grid.clientWidth || !grid.clientHeight) return;
    for (const [id, entry] of terminals) {
      if (!workspace().layout[id] || !entry.element.clientWidth || !entry.element.clientHeight) continue;
      try {
        entry.fit.fit();
        if (document.hidden || !entry.owner) continue;
        const { cols, rows } = entry.term;
        if (entry.lastResize?.[0] === cols && entry.lastResize[1] === rows) continue;
        const resize = [cols, rows];
        if (entry.socket.send(JSON.stringify({ resize }))) entry.lastResize = resize;
      } catch { /* The terminal or socket may not be ready. */ }
    }
  }

  function setupTerminal(pane, element) {
    const term = new Terminal({ allowTransparency: true, scrollback: store.state.settings.scrollback || 5000 });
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
        confirmAction('Paste multiple lines?', 'This will send multiple lines to the terminal.', perform);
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
          gain.gain.value = 0.04 * (window.suiteVolume ?? 1);
          gain.connect(audio.destination);
          const finish = () => audio.close();
          const ring = () => {
            oscillator.frequency.value = 880;
            oscillator.connect(gain);
            oscillator.onended = finish;
            oscillator.start();
            oscillator.stop(audio.currentTime + 0.1);
          };
          const clip = window.localSounds?.get('bell');
          if (!clip) ring();
          else audio.decodeAudioData(clip).then(buffer => {
            if (store.state.settings.attentionAlert !== 'bell') return finish();
            const source = audio.createBufferSource();
            source.buffer = buffer;
            source.connect(gain);
            source.onended = finish;
            source.start();
          }, () => store.state.settings.attentionAlert === 'bell' ? ring() : finish());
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
      ? managedPane(element, data => entry.socket?.send(JSON.stringify(data)), showNotice, () => pane.title) : null;
    entry.managed = managed;
    managed?.setTurnAction(store.state.settings.managedTurnAction);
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

  const fitObserver = new ResizeObserver(scheduleFit);
  fitObserver.observe(grid);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) fitAll();
  });

  document.addEventListener('termgrid:theme-pack', refreshAppearance);
  function refreshAppearance() {
    for (const entry of terminals.values()) {
      applyTerminalAppearance(entry.term);
      entry.managed?.setTurnAction(store.state.settings.managedTurnAction);
    }
  }

  function setScrollback(lines) {
    for (const entry of terminals.values()) entry.term.options.scrollback = lines;
  }

  function dispose(id) {
    terminals.get(id)?.dispose();
    terminals.delete(id);
  }

  function activeBuffer(id) {
    return terminals.get(id).term.buffer.active;
  }

  function inputReady(id) {
    const entry = terminals.get(id);
    return Boolean(entry?.owner && !entry.replaying &&
      (entry.managed ? entry.managed.inputReady : !entry.term.options.disableStdin));
  }

  return { setupTerminal, inputReady, prepareDesktop: () => fitAll(true), scheduleFit, flush, refreshAppearance, setScrollback, dispose, activeBuffer };
}
