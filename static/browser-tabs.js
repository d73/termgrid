// Only the desktop launcher opts in. Direct web clients retain the in-page switcher.
export const browserWorkspace = new URL(location.href).searchParams.get('workspace');
const lockName = id => 'termgrid:workspace:' + id;

export function claimWorkspace(id) {
  // A duplicate tab must not attach to a terminal or mount a second draft.
  return new Promise((resolve, reject) => {
    navigator.locks.request(lockName(id), { ifAvailable: true }, lock => {
      resolve(Boolean(lock));
      if (lock) return new Promise(() => {}); // released when this document goes away
    }).catch(reject);
  });
}

export async function openWorkspace(space, showNotice) {
  const { held } = await navigator.locks.query();
  if (held.some(lock => lock.name === lockName(space.id))) {
    showNotice(space.name + ' is already open. Select its Chrome tab.');
    return;
  }
  const url = new URL(location.href);
  url.hash = '';
  url.searchParams.set('workspace', space.id);
  const tab = window.open(url.href, '_blank');
  if (tab) tab.opener = null;
  else showNotice('Chrome blocked the tab. Allow popups or use the workspace name to try again.');
}
