import { store } from './workspace-store.js';
import { el } from './dom.js';

export function createSidePanes(grid, scheduleSave, scheduleFit) {
  const views = grid.parentElement;
  const stage = views.parentElement;
  const frames = new Map();
  const handle = el('div', { className: 'side-divider', attrs: {
    role: 'separator', tabindex: 0, 'aria-orientation': 'vertical',
    'aria-label': 'Resize side pane', 'aria-valuemin': 20, 'aria-valuemax': 80,
  } });
  views.prepend(handle);
  handle.hidden = true;
  return (space, spaces) => {
    const side = space.sidePane;
    const split = Boolean(side && Object.keys(space.layout).length && !space.maximized);
    const visible = side && !space.maximized;
    stage.classList.toggle('side-split', split);
    stage.classList.toggle('side-builder', Boolean(visible && side === 'builder'));
    handle.hidden = !split;
    function resize(percent) {
      stage.style.setProperty('--side-width', percent + '%');
      handle.setAttribute('aria-valuenow', percent);
      scheduleFit();
    }
    if (split) {
      resize(space.sideWidth || 40);
      const change = value => {
        space.sideWidth = Math.min(80, Math.max(20, Math.round(value)));
        resize(space.sideWidth);
      };
      handle.onpointerdown = event => {
        handle.setPointerCapture(event.pointerId);
        handle.onpointermove = e => {
          const rect = stage.getBoundingClientRect();
          change(100 * (e.clientX - rect.left) / rect.width);
        };
        handle.onlostpointercapture = () => {
          handle.onpointermove = null;
          scheduleSave();
        };
      };
      handle.onkeydown = event => {
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        change((space.sideWidth || 40) + (event.key === 'ArrowLeft' ? -2 : 2));
        scheduleSave();
      };
    }
    for (const [id, frame] of frames) {
      if (!spaces.some(item => item.id === id && item.sidePane === frame.dataset.side)) {
        frame.remove();
        frames.delete(id);
      } else frame.hidden = !visible || id !== space.id;
    }
    if (visible && store.state.chatPort && side.startsWith('chat:') && !frames.has(space.id)) {
      const frame = document.querySelector('#web-workspace-template').content.querySelector('iframe').cloneNode();
      frame.className = 'side-chat';
      frame.dataset.side = side;
      frame.title = 'Chatroom';
      const url = new URL(`http://127.0.0.1:${store.state.chatPort}/`);
      if (side.slice(5)) url.searchParams.set('room', side.slice(5));
      frame.allow = 'microphone ' + url.origin;
      frame.src = url.href;
      views.prepend(frame);
      frames.set(space.id, frame);
    }
    return Boolean(visible && !split);
  };
}
