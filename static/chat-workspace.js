// Keep one frame mounted so switching workspaces preserves the room and draft.
export function setupChatWorkspace({ grid, scheduleFit, updateTabs }) {
  const tab = document.querySelector('.chat-tab');
  const view = document.querySelector('#chat-workspace');
  const frame = view.querySelector('iframe');
  const state = view.querySelector('.chat-state');
  const message = state.querySelector('[role=status]');
  const retry = state.querySelector('button');
  let loading = false;
  let reload = false;
  let timeout;

  function unavailable(text) {
    clearTimeout(timeout);
    frame.hidden = true;
    state.hidden = false;
    message.textContent = text;
    retry.hidden = false;
    loading = false;
  }
  document.addEventListener('securitypolicyviolation', event => {
    if (!frame.hasAttribute('src') || event.effectiveDirective !== 'frame-src') return;
    reload = true;
    retry.textContent = 'Reload TermGrid';
    unavailable('The aiChat address changed. Reload TermGrid to connect to the new address.');
  });
  frame.addEventListener('load', () => {
    if (!loading || !frame.hasAttribute('src') || reload) return;
    clearTimeout(timeout);
    loading = false;
    state.hidden = true;
    frame.hidden = false;
  });
  async function connect() {
    if (loading || !frame.hidden) return;
    if (reload) {
      history.replaceState(null, '', '#aichat');
      location.reload();
      return;
    }
    loading = true;
    retry.hidden = true;
    message.textContent = 'Connecting to aiChat…';
    try {
      const response = await fetch('/api/chat-workspace', { cache: 'no-store', signal: AbortSignal.timeout(6000) });
      if (!response.ok) throw new Error();
      const { origin } = await response.json();
      if (!/^http:\/\/127\.0\.0\.1:\d{4,5}$/.test(origin) || origin === location.origin) throw new Error();
      frame.src = origin + '/';
      timeout = setTimeout(() => unavailable('aiChat took too long to load. Try again.'), 20000);
    } catch {
      unavailable('aiChat is unavailable. Start the room, then retry.');
    }
  }
  retry.addEventListener('click', connect);
  function select(active) {
    view.hidden = !active;
    grid.hidden = active;
    tab.setAttribute('aria-pressed', String(active));
    updateTabs();
    if (active) connect();
    else scheduleFit();
  }
  tab.hidden = false;
  tab.addEventListener('click', () => select(view.hidden));
  if (location.hash === '#aichat') {
    history.replaceState(null, '', location.pathname + location.search);
    select(true);
  }
  return () => {
    if (view.hidden) return false;
    select(false);
    return true;
  };
}
