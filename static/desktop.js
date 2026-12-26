// Retry a rejected settings
// PUT against a fresh revision, but never replay pane creation or start actions.
export async function writeHostedLayout(transport, write, base, local, id) {
  for (let attempt = 0; ; attempt++) {
    const latest = await transport.bootstrap();
    const proposal = local && structuredClone(local);
    mergeDesktopSettings(base, proposal, latest.settings, id);
    try {
      return await write(latest.revision, proposal);
    } catch (error) {
      if (!proposal || attempt || error.code !== 'layout_conflict') throw error;
    }
  }
}

export function workspaceInputStatus(space, panes, inputReady) {
  const waiting = [];
  const ids = Object.keys(space.layout || {});
  for (const id of ids) {
    const pane = panes.find(item => item.id === id);
    // Manual panes expose a Start button and have no socket until started.
    if ((pane?.status === 'stopped' && !pane.autoStart) || (pane?.status === 'running' && inputReady(id))) continue;
    waiting.push(pane?.title || id);
  }
  const count = ids.length - waiting.length;
  if (space.type === 'web') {
    const frame = document.querySelector('.web-workspace:not([hidden]) iframe');
    const ready = space.url === 'termgrid://aichat'
      ? frame?.closest('.embedded-aichat') : frame?.dataset.loaded;
    if (!ready) waiting.push(space.name);
  }
  if (space.sidePane?.startsWith('chat:') && !space.maximized &&
      !document.querySelector('iframe.side-chat.embedded-aichat:not([hidden])')) waiting.push('Chat');
  return { count, total: ids.length, waiting, usable: !waiting.length };
}

export function desktopWorkspace(tabs, state, showNotice, scheduleFit, tabBar) {
  const bridge = window.chrome?.webview;
  const native = Boolean(bridge && location.hash.startsWith('#desktop='));
  if (!native) return null;
  // Older layouts can mix host labels. All workspaces now share one native roster.
  let spaces = state.settings.workspaces;
  document.body.classList.add('desktop-host');
  const initial = spaces.find(space => space.id === state.settings.activeWorkspaceId) || spaces[0];
  const id = decodeURIComponent(location.hash.slice('#desktop='.length)) || initial.id;
  const selected = spaces.findIndex(space => space.id === id);
  if (selected < 0) throw new Error('Workspace unavailable. Reopen the desktop host.');
  const send = (action, target = id) => bridge.postMessage({ action, target });
  document.querySelector('[data-action="add-workspace"]').remove();
  // Selection publishes the native order to every view, including a newly loaded one.
  // Carry the requested section across the switch without remounting an app iframe.
  let showSettings, accelerator;
  const intent = key => 'suite.open.' + key;
  let supportsTeamTabs = false, supportsDeployment = false;
  let pending, checkInput;
  let closed = [], detached = [], order = spaces.map(space => space.id), canDrag = false;
  const bar = tabs.closest('.topbar');
  let drag;
  function track(event, phase) {
    const scale = window.devicePixelRatio;
    bridge.postMessage({ action: phase, target: drag.id,
      x: Math.round(event.clientX * scale), y: Math.round(event.clientY * scale) });
  }
  function cancel() {
    if (drag?.moving) bridge.postMessage({ action: 'cancelDrag', target: drag.id });
    drag?.pill?.remove();
    drag = null;
  }
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && drag) {
      event.stopImmediatePropagation();
      cancel();
    }
  }, true);
  // WebView2 can blur while focus transfers between native windows.
  // Pointer capture, not focus, determines whether the drag is still live.
  function enableDrag(tab, space) {
    tab.classList.add('movable');
    let suppressClick = false;
    tab.onpointerdown = event => {
      if (event.target.closest('button.icon-button,input') || event.button !== 0 || !event.isPrimary) return;
      suppressClick = false;
      tab.setPointerCapture(event.pointerId);
      drag = { id: space.id, label: space.name, pointer: event.pointerId, x: event.clientX, y: event.clientY };
    };
    tab.onpointermove = event => {
      if (drag?.pointer !== event.pointerId) return;
      if (event.pointerType === 'mouse' && !(event.buttons & 1)) return cancel();
      if (!drag.moving && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 8) return;
      suppressClick = drag.moving = true;
      // A separate native preview window can steal focus and cancel capture.
      if (!drag.pill) {
        drag.pill = document.createElement('div');
        drag.pill.className = 'drag-pill';
        drag.pill.textContent = drag.label;
        document.body.append(drag.pill);
      }
      drag.pill.style.left = event.clientX + 12 + 'px';
      drag.pill.style.top = event.clientY + 16 + 'px';
      track(event, 'drag');
    };
    tab.onpointerup = event => {
      if (drag?.pointer !== event.pointerId) return;
      if (drag.moving) track(event, 'drop');
      drag.pill?.remove();
      drag = null;
    };
    tab.onlostpointercapture = tab.onpointercancel = cancel;
    tab.addEventListener('click', event => {
      if (suppressClick && event.detail) event.stopImmediatePropagation();
    }, true);
  }
  function preview({ x, y, target, phase }) {
    tabs.querySelectorAll('.insert-left,.insert-right').forEach(el => el.classList.remove('insert-left', 'insert-right'));
    if (phase === 'cancelDrag') return;
    x /= devicePixelRatio;
    y /= devicePixelRatio;
    const bounds = bar.getBoundingClientRect();
    const inside = x >= bounds.left && x <= bounds.right && y >= bounds.top && y <= bounds.bottom;
    if (!inside) {
      if (phase === 'drop' && !detached.includes(target) &&
          (x < -12 || x > bounds.right + 12 || y < -12 || y > bounds.bottom + 12)) {
        send('tear', target);
      }
      return;
    }
    const others = [...tabs.querySelectorAll('[data-workspace]')].filter(tab => tab.dataset.workspace !== target);
    const before = others.find(tab => {
      const rect = tab.getBoundingClientRect();
      return x < rect.left + rect.width / 2;
    });
    if (phase === 'drop') {
      bridge.postMessage({ action: 'dock', target, before: before?.dataset.workspace ?? null });
    } else {
      (before || others.at(-1))?.classList.add(before ? 'insert-left' : 'insert-right');
    }
  }
  function updateTabs() {
    spaces = state.settings.workspaces;
    if (drag || tabBar?.editing()) return;
    const floating = detached.includes(id);
    tabs.replaceChildren();
    for (const key of order) {
      const space = spaces.find(item => item.id === key);
      if (floating && space.id !== id) continue;
      const active = space.id === id && tabBar;
      const tab = document.createElement(active ? 'div' : 'button');
      const away = !floating && detached.includes(space.id);
      tab.className = 'tab';
      tab.dataset.workspace = space.id;
      if (!away && (floating || spaces.length - detached.length > 1)) {
        if (canDrag) enableDrag(tab, space);
        if (space.id === id) {
          tab.setAttribute('aria-keyshortcuts', 'Control+Shift+D');
          tab.onkeydown = event => {
            if (event.ctrlKey && event.shiftKey && event.code === 'KeyD' && !event.repeat) {
              event.preventDefault();
              send(floating ? 'return' : 'detach');
            }
          };
        }
      }
      tab.textContent = space.name + (away ? ' ↗' : '');
      tab.setAttribute('aria-selected', String(space.id === id));
      if (away) tab.title = 'Focus detached workspace';
      if (active) {
        tab.tabIndex = 0;
        tab.setAttribute('role', 'button');
        tabBar.desktopActions(tab, space, () => send('closeEmpty'), order.length === 1);
      } else {
        tab.onclick = () => send('select', space.id);
      }
      tabs.append(tab);
    }
  }
  bridge.addEventListener('message', ({ data }) => {
    if (data.checkInput) {
      bridge.postMessage({ action: 'inputStatus', target: id, ...checkInput() });
      return;
    }
    if (data.deployment) {
      if (pending?.token !== data.deployment) return;
      if (data.finished) pending.finish(data.failure);
      else pending.progress(data);
      return;
    }
    if (data.accelerator) return accelerator?.(data.accelerator);
    if (data.error) return showNotice(data.error);
    if (data.phase) return preview(data);
    // A running older executable may load newer static assets after an update.
    supportsTeamTabs = data.teamTabs === true;
    supportsDeployment = data.deploymentReady === true;
    canDrag = Array.isArray(data.order);
    if (canDrag) order = data.order;
    cancel();
    detached = data.detached;
    closed = data.closed || [];
    window.dispatchEvent(new Event("workspace-history"));
    updateTabs();
    let section, until;
    const key = intent(id);
    try {
      until = Number(localStorage.getItem(key));
      if (until) {
        section = localStorage.getItem(key + '.section');
        localStorage.removeItem(key);
        localStorage.removeItem(key + '.section');
      }
    } catch {
      // A storage failure must not interrupt native tab layout.
      until = 0;
    }
    if (until > Date.now() && !detached.includes(id)) showSettings?.(section);
    requestAnimationFrame(scheduleFit);
  });
  return {
    selected, updateTabs,
    get supportsTeamTabs() { return supportsTeamTabs; },
    get supportsDeployment() { return supportsDeployment; },
    teamTabs(next, builder, progress) {
      if (!supportsTeamTabs || builder?.id !== id) return false;
      cancel();
      closed = [];
      state = next;
      spaces = next.settings.workspaces;
      order = spaces.map(space => space.id);
      detached = [];
      const message = { action: 'teamTabs', target: id, ids: order,
        team: next.managedTeam, selected: next.settings.activeWorkspaceId };
      if (!progress) {
        bridge.postMessage(message);
        return true;
      }
      const targets = spaces.filter(space => space.id !== id);
      progress({ targets });
      const token = crypto.randomUUID();
      return new Promise((resolve, reject) => {
        function finish(error) {
          clearTimeout(timer);
          pending = null;
          if (error) reject(new Error(error));
          else resolve(true);
        }
        const timer = setTimeout(() => finish('Desktop did not confirm workspace readiness.'),
          120000 + targets.length * 20000);
        pending = { token, progress, finish };
        try { bridge.postMessage({ ...message, deployment: token }); }
        catch (error) { finish(error.message); }
      });
    },
    closedWorkspaces: () => closed.map(key=>spaces.find(space=>space.id===key)).filter(Boolean),
    restoreWorkspace: key => { if (closed.includes(key)) send('restoreWorkspace',key); },
    closeWorkspace: () => send('closeEmpty'),
    shutdown: () => send('shutdown'),
    sessionChanged: () => send('sessionChanged'),
    roster: () => ({order, detached}),
    onAccelerator(callback) { accelerator = callback; },
    onSettings(callback) { showSettings = callback; },
    selectSettings(target, section = '') {
      if (detached.includes(target) || detached.includes(id)) return;
      const key = intent(target);
      try {
        localStorage.removeItem(key);
        localStorage.setItem(key + '.section', section);
        localStorage.setItem(key, String(Date.now() + 15000));
      } catch {
        showNotice('Open Settings in the target workspace. Browser storage is unavailable.');
        return;
      }
      send('select',target);
    },
    ready(probe) {
      checkInput = probe;
      bridge.postMessage({ action: 'ready', target: id, team: state.managedTeam, ids: spaces.map(s => s.id) });
    },
  };
}

// Only the pinned workspace may be replaced. Preserve other windows' writes,
// and reject overlapping changes rather than silently overwriting them.
export function mergeDesktopSettings(base, proposed, current, id) {
  // The backend rebuilds authored fields in schema order after each save.
  function equal(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every(key => Object.hasOwn(b, key) && equal(a[key], b[key]));
  }
  const roster = settings => settings.workspaces.map(space => [space.id, space.host]);
  const own = settings => settings.workspaces.find(space => space.id === id);
  function conflict() {
    throw Object.assign(new Error('Workspace changed elsewhere. Reopen the desktop host.'), { code: 'layout_conflict' });
  }
  if (!own(base) || !equal(roster(base), roster(current)) || !equal(own(base), own(current))) conflict();
  if (!proposed) return;
  if (!equal(roster(base), roster(proposed))) conflict();
  proposed.workspaces = current.workspaces.map(space => space.id === id ? own(proposed) : space);
  proposed.activeWorkspaceId = current.activeWorkspaceId;
  for (const [key, value] of Object.entries(current)) {
    if (key === 'workspaces' || key === 'activeWorkspaceId') continue;
    if (equal(base[key], proposed[key])) proposed[key] = value;
    else if (!equal(base[key], value) && !equal(value, proposed[key])) conflict();
  }
}

// Each native view owns its pinned workspace. Only copy sibling labels, so
// refreshing a tab strip never replaces an in-progress edit or pane layout.
export function refreshSiblingNames(settings, saved, latest, pinned) {
  const names = new Map(latest.workspaces.map(space => [space.id, space.name]));
  let changed = false;
  for (const space of settings.workspaces) {
    if (space.id === pinned || !names.has(space.id)) continue;
    const baseline = saved.workspaces.find(item => item.id === space.id);
    if (!baseline || baseline.name !== space.name || space.name === names.get(space.id)) continue;
    baseline.name = space.name = names.get(space.id);
    changed = true;
  }
  return changed;
}
