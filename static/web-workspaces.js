// Mount on first selection. Keeping each frame in place preserves its session.
export const isBuilder = space => space.type === 'web' && space.url === 'termgrid://team-builder';

export function createWebWorkspaces(grid, selectBuilder) {
  const views = new Map();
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
    const builder = isBuilder(space);
    selectBuilder(builder, workspaces);
    if (builder || !web) return builder;

    let view = views.get(space.id);
    if (!view) {
      view = document.querySelector('#web-workspace-template').content.firstElementChild.cloneNode(true);
      const frame = view.querySelector('iframe');
      frame.dataset.workspaceId = space.id;
      const link = view.querySelector('a');
      const reload = view.querySelector('button');
      const url = new URL(space.url);
      if (!['http:', 'https:'].includes(url.protocol) || url.origin === location.origin) {
        view.textContent = 'Choose a web address separate from TermGrid.';
      } else {
        // Match open_chat_first and keep permission scoped across redirects.
        if (['http://127.0.0.1:8338', 'http://localhost:8338'].includes(url.origin)) {
          frame.allow = 'microphone ' + url.origin;
        }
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
    if (frame) frame.title = space.name;
    return true;
  };
}
