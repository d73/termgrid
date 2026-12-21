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
  const action = document.createElement('button');
  action.disabled = true;
  action.textContent = 'Detach';
  action.dataset.action = 'detach';
  document.querySelector('[data-action="add-workspace"]').replaceWith(action);
  let showSettings;
  const intent = key => 'suite.open.' + key;
  let detached = [];
  function updateTabs() {
    const floating = detached.includes(id);
    action.textContent = floating ? 'Return to TermGrid' : 'Detach';
    action.onclick = () => send(floating ? 'return' : 'detach');
    tabs.replaceChildren();
    for (const space of spaces) {
      if (floating && space.id !== id) continue;
      const tab = document.createElement('button');
      const away = !floating && detached.includes(space.id);
      tab.className = 'tab';
      tab.textContent = space.name + (away ? ' ↗' : '');
      tab.setAttribute('aria-selected', String(space.id === id));
      if (away) tab.title = 'Focus detached workspace';
      tab.onclick = () => send('select', space.id);
      tabs.append(tab);
    }
  }
  bridge.addEventListener('message', ({ data }) => {
    if (data.error) return showNotice(data.error);
    detached = data.detached;
    action.disabled = !detached.includes(id) && spaces.length - detached.length <= 1;
    updateTabs();
    const until = Number(localStorage.getItem(intent(id)));
    if (until) {
      localStorage.removeItem(intent(id));
      if (until > Date.now() && !detached.includes(id)) showSettings?.();
    }
    requestAnimationFrame(scheduleFit);
  });
  return {
    selected, updateTabs,
    roster: () => ({order: spaces.map(space => space.id), detached}),
    onSettings(callback) { showSettings = callback; },
    selectSettings(target) {
      if (detached.includes(target) || detached.includes(id)) return;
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
