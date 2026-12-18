import { createInboxButton } from './inbox.js';

// Mount on first selection. Keeping each frame in place preserves its session.
export function createWebWorkspaces(grid) {
  const views = new Map();
  const inbox = createInboxButton();
  return (space, workspaces) => {
    const web = space.type === 'web';
    grid.hidden = web;
    for (const [id, view] of views) {
      if (workspaces.some(item => item.id === id && item.type === 'web')) {
        view.hidden = !web || id !== space.id;
      } else {
        view.remove();
        views.delete(id);
      }
    }
    if (!web) {
      inbox.select(null);
      return false;
    }

    let view = views.get(space.id);
    if (!view) {
      view = document.querySelector('#web-workspace-template').content.firstElementChild.cloneNode(true);
      const frame = view.querySelector('iframe');
      const link = view.querySelector('a');
      const reload = view.querySelector('button');
      const url = new URL(space.url);
      if (!['http:', 'https:'].includes(url.protocol) || url.origin === location.origin) {
        view.textContent = 'Choose a web address separate from TermGrid.';
      } else {
        inbox.connect(frame, url.origin);
        link.href = url.href;
        link.textContent = url.origin + ' ↗';
        link.setAttribute('aria-label', 'Open ' + url.origin + ' in a new tab');
        reload.onclick = () => { frame.src = url.href; };
        frame.src = url.href;
      }
      grid.after(view);
      views.set(space.id, view);
    }
    view.hidden = false;
    view.setAttribute('aria-label', space.name);
    const frame = view.querySelector('iframe');
    inbox.select(frame);
    if (frame) frame.title = space.name;
    return true;
  };
}
