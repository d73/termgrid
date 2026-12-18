// The native host owns selection. Each page stays pinned to one workspace.
export function desktopWorkspace(tabs, state, showNotice, scheduleFit) {
  const bridge = window.chrome?.webview;
  if (!bridge || !location.hash.startsWith('#desktop=')) return null;
  document.body.classList.add('desktop-host');
  const spaces = state.settings.workspaces;
  const id = decodeURIComponent(location.hash.slice('#desktop='.length)) || state.settings.activeWorkspaceId || spaces[0].id;
  const selected = spaces.findIndex(space => space.id === id);
  if (selected < 0) throw new Error('Workspace unavailable. Reopen the desktop host.');
  const send = (action, target = id) => bridge.postMessage({ action, target });
  const action = document.createElement('button');
  action.disabled = true;
  action.textContent = 'Detach';
  action.dataset.action = 'detach';
  document.querySelector('[data-action="add-workspace"]').replaceWith(action);
  // Team changes replace the service session and invalidate every mounted view.
  document.querySelector('[data-action="teams"]').hidden = true;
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
    requestAnimationFrame(scheduleFit);
  });
  return {
    selected, updateTabs,
    ready: () => bridge.postMessage({ action: 'ready', target: id, ids: spaces.map(s => s.id) }),
  };
}

// Only the pinned workspace may be replaced. Preserve other windows' writes,
// and reject overlapping changes rather than silently overwriting them.
export function mergeDesktopSettings(base, proposed, current, id) {
  const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const roster = settings => settings.workspaces.map(space => space.id);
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
