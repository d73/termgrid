// Managed pane content is untrusted text. Never interpret terminal escapes or markup.
export function runtimeLabel(view) {
  if (!view || view.state === 'connecting') return 'Connecting…';
  if (view.state === 'offline') return 'Offline';
  if (view.incident === 'reconcile') return 'Check prior work before continuing';
  if (view.incident === 'auth') return 'Sign-in required';
  if (view.incident) return 'Rate-Limited';
  if (view.needsInput) return 'Blocked on You';
  if (view.interrupting) return 'Stopping…';
  if (view.state === 'working') return view.tool ? 'Working · ' + view.tool : 'Working';
  return 'Idle';
}

export function managedPane(element, send, notify) {
  function node(parent, type, text) {
    const child = document.createElement(type);
    if (text) child.textContent = text;
    parent.append(child);
    return child;
  }
  const root = node(element, 'section');
  root.className = 'managed-view';
  const top = node(root, 'div');
  const status = node(top, 'strong', 'Connecting…');
  status.setAttribute('role', 'status');
  const claim = node(top, 'button', 'Take control');
  claim.onclick = () => send({ focus: true });
  const stop = node(top, 'button', 'Interrupt');
  const log = node(root, 'article');
  log.tabIndex = 0;
  log.setAttribute('aria-label', 'Conversation');
  const request = node(root, 'aside');
  const form = node(root, 'form');
  const input = node(form, 'textarea');
  input.rows = 2;
  input.placeholder = 'Message agent';
  input.setAttribute('aria-label', input.placeholder);
  const submit = node(form, 'button', 'Send');
  let state, owner = false, pending = null, lastRequest;
  function command(action, fields = {}) {
    if (!owner || !state || pending) return;
    const payload = { version: 1, generation: state.generation, revision: state.revision,
      id: crypto.randomUUID(), action, ...fields };
    if (send({ managed: payload })) pending = action;
    else notify('Disconnected. Check the conversation before sending again.');
    paint();
  }
  stop.onclick = () => command('interrupt');
  form.onsubmit = event => {
    event.preventDefault();
    if (!submit.disabled && input.value.trim()) command('send', { text: input.value });
  };
  function paint() {
    const item = state?.requests?.[0];
    const idle = state?.state === 'idle';
    const blocked = !owner || Boolean(pending);
    claim.hidden = owner || !state;
    stop.hidden = state?.state !== 'working';
    stop.disabled = blocked || state?.interrupting;
    input.disabled = submit.disabled = blocked || !idle;
    submit.textContent = state?.incident ? 'Retry' : 'Send';
    const outcome = { failed: 'Turn failed', cancelled: 'Cancelled', delivery_unknown: 'Delivery unknown',
      interrupt_rejected: 'Interrupt rejected. Try again.' }[state?.outcome];
    status.textContent = [runtimeLabel(state), outcome].filter(Boolean).join(' · ');
    request.hidden = !item;
    if (item?.id !== lastRequest) {
      request.replaceChildren();
      lastRequest = item?.id;
      if (item) {
        node(request, 'pre', item.detail);
        const answer = value => command('answer', { request: item.id, answer: value });
        if (item.kind === 'input') {
          const field = node(request, 'textarea');
          field.setAttribute('aria-label', 'Answer');
          field.maxLength = 4096;
          node(request, 'button', 'Answer').onclick = () => answer(field.value);
        } else {
          for (const choice of item.choices) node(request, 'button', choice).onclick = () => answer(choice);
        }
      }
    }
    for (const control of request.querySelectorAll('button,textarea')) control.disabled = blocked;
  }
  paint();
  return {
    ownership(value) { owner = value; paint(); },
    disconnect() {
      if (pending) notify('Delivery unknown. Check the conversation before sending again.');
      pending = null;
      owner = false;
      state = { state: 'offline' };
      paint();
    },
    receive(view, result) {
      if (result) {
        if (result === 'queued' && pending === 'send') input.value = '';
        if (result !== 'queued') notify('Agent request ' + result + '. Check the current state before retrying.');
        pending = null;
      }
      if (view) {
        if (state?.generation === view.generation && state.revision > view.revision) return;
        const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 50;
        state = view;
        log.replaceChildren();
        for (const line of view.messages) {
          const sender = line.source === 'aichat' ? 'aiChat' : 'You';
          node(log, 'b', line.role === 'user' ? sender : view.provider);
          node(log, 'pre', line.text);
        }
        if (follow) log.scrollTop = log.scrollHeight;
      }
      paint();
    },
  };
}
