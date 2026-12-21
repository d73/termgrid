// Keep the complete roster in memory for revision-checked settings writes.
// Only render (and therefore attach terminals for) this host's workspaces.
export function hostWorkspaces(spaces, native) {
  if (!spaces.some(space => space.host)) return spaces;
  return spaces.filter(space => (space.host === 'webview2') === native);
}

// Chrome and WebView2 use different lock managers. Retry a rejected settings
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

export function desktopWorkspace(tabs, state, showNotice, scheduleFit, selectChrome) {
  const bridge = window.chrome?.webview;
  const native = Boolean(bridge && location.hash.startsWith('#desktop='));
  const all = state.settings.workspaces;
  const spaces = hostWorkspaces(all, native);
  if (!native && spaces.length === all.length) return null;
  if (!spaces.length) throw new Error('No workspaces are configured for this host. Check start.jsonc.');
  document.body.classList.add('desktop-host');
  const initial = spaces.find(space => space.id === state.settings.activeWorkspaceId) || spaces[0];
  if (!native) {
    document.querySelector('[data-action="add-workspace"]').remove();
    return {
      selected: all.indexOf(initial),
      roster: () => ({order: hostWorkspaces(state.settings.workspaces, false).map(space=>space.id)}),
      updateTabs() {
        tabs.replaceChildren();
        for (const space of hostWorkspaces(state.settings.workspaces, false)) {
          const tab = document.createElement('button');
          tab.className = 'tab';
          tab.dataset.workspace = space.id;
          tab.textContent = space.name;
          tab.setAttribute('aria-selected', String(space.id === state.settings.activeWorkspaceId));
          tab.onclick = () => selectChrome(state.settings.workspaces.indexOf(space));
          tabs.append(tab);
        }
      },
    };
  }
  const id = decodeURIComponent(location.hash.slice('#desktop='.length)) || initial.id;
  const selected = spaces.some(space => space.id === id) ? all.findIndex(space => space.id === id) : -1;
  if (selected < 0) throw new Error('Workspace unavailable. Reopen the desktop host.');
  const send = (action, target = id) => bridge.postMessage({ action, target });
  document.querySelector('[data-action="add-workspace"]').remove();
  // Selection publishes the native order to every view, including a newly loaded one.
  // Carry the requested section across the switch without remounting an app iframe.
  let showSettings;
  const intent = key => 'suite.open.' + key;
  let detached = [], order = spaces.map(space => space.id), canDrag = false;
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
      if (event.button !== 0 || !event.isPrimary) return;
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
    if (drag) return;
    const floating = detached.includes(id);
    tabs.replaceChildren();
    for (const key of order) {
      const space = spaces.find(item => item.id === key);
      if (floating && space.id !== id) continue;
      const tab = document.createElement('button');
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
      tab.onclick = () => send('select', space.id);
      tabs.append(tab);
    }
  }
  bridge.addEventListener('message', ({ data }) => {
    if (data.error) return showNotice(data.error);
    if (data.phase) return preview(data);
    // A running older executable may load newer static assets after an update.
    canDrag = Array.isArray(data.order);
    if (canDrag) order = data.order;
    cancel();
    detached = data.detached;
    updateTabs();
    const until = Number(localStorage.getItem(intent(id)));
    if (until) {
      localStorage.removeItem(intent(id));
      if (until > Date.now() && !detached.includes(id)) {
        const section = localStorage.getItem(intent(id)+'.section');
        localStorage.removeItem(intent(id)+'.section');
        showSettings?.(section);
      }
    }
    requestAnimationFrame(scheduleFit);
  });
  return {
    selected, updateTabs,
    roster: () => ({order, detached}),
    onSettings(callback) { showSettings = callback; },
    selectSettings(target, section = '') {
      if (detached.includes(target) || detached.includes(id)) return;
      localStorage.setItem(intent(target)+'.section',section);
      localStorage.setItem(intent(target),String(Date.now()+15000));
      send('select',target);
    },
    ready: () => bridge.postMessage({ action: 'ready', target: id, ids: spaces.map(s => s.id) }),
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
