// Only the mounted chat workspace controls its toolbar button. Messages and
// credentials stay inside the frame. The host can only toggle the panel.
export function createInboxButton() {
  const button = document.createElement('button');
  button.type = 'button';
  button.hidden = true;
  button.dataset.tooltip = 'Inbox';
  button.className = 'workspace-inbox';
  button.innerHTML = '<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M3 13 7 4h10l4 9v7H3z M3 13h5l2 3h4l2-3h5"/></svg><span></span>';
  document.querySelector('.topbar').append(button);
  const connections = new WeakMap();
  let active;
  function render() {
    const state = connections.get(active);
    button.hidden = !state;
    if (!state) return;
    button.lastElementChild.textContent = state.count ?? '–';
    button.setAttribute('aria-label', 'Inbox, ' + (state.count ?? 'unknown') + ' unanswered');
    button.setAttribute('aria-expanded', String(state.open));
  }
  button.onclick = () => connections.get(active)?.port.postMessage('toggle');
  return {
    select(frame) {
      active = frame;
      render();
    },
    connect(frame, origin) {
      if (!/^http:\/\/(localhost|127\.0\.0\.1):\d+$/.test(origin)) return;
      frame.addEventListener('load', () => {
        connections.get(frame)?.port.close();
        connections.delete(frame);
        render();
        const { port1, port2 } = new MessageChannel();
        port1.onmessage = ({ data }) => {
          if (data?.type !== 'inbox-state' || typeof data.open !== 'boolean'
              || !(data.count === null || Number.isSafeInteger(data.count) && data.count >= 0)) return;
          connections.set(frame, { port: port1, open: data.open, count: data.count });
          render();
        };
        frame.contentWindow.postMessage('termgrid-inbox-v1', origin, [port2]);
      });
    }
  };
}
