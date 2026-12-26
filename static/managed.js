// Managed pane content is untrusted text. Never interpret terminal escapes or markup.
export function runtimeLabel(view) {
  if (view?.queuePaused === 'emergency' && view.state === 'connecting') return 'Team stopped';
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

export function managedPane(element, send, notify, paneTitle) {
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
  const box = node(root, 'section');
  box.className = 'queue-box';
  box.setAttribute('aria-label', 'Follow-up queue');
  const form = node(root, 'form');
  const input = node(form, 'textarea');
  input.rows = 2;
  input.placeholder = 'Message agent';
  input.setAttribute('aria-label', input.placeholder);
  const submit = node(form, 'button', 'Send');
  submit.type = 'submit';
  const secondary = node(form, 'button');
  secondary.type = 'button';
  let turnAction = 'queue';
  let state, owner = false, pending = null, lastRequest, lastQueue;
  let lastConversation, lastSender;
  function paintConversation(view) {
    const sender = paneTitle()?.trim() || view.provider;
    const conversation = JSON.stringify([view.generation, view.messages]);
    const changed = conversation !== lastConversation;
    if (!changed && sender === lastSender) return;

    lastConversation = conversation;
    lastSender = sender;
    const scrollTop = log.scrollTop;
    const expanded = new Set(Array.from(log.querySelectorAll('details[open]'), item => item.dataset.key));
    log.replaceChildren();
    for (const line of view.messages) {
      const meta = node(log, 'div');
      meta.className = 'managed-message-meta';
      const author = line.source === 'aichat' ? 'aiChat' : line.role === 'user' ? 'You' : sender;
      const delivery = line.steer ? (line.rejected ? ' · Steer not delivered' : ' · Steer') : '';
      const label = node(meta, 'b', author + delivery);
      label.className = 'managed-sender';
      if (line.steer && line.rejected) label.classList.add('steer-rejected');
      const stamp = new Date(typeof line.createdAt === 'string' ? line.createdAt : NaN);
      if (Number.isFinite(stamp.getTime())) {
        const group = node(meta, 'span');
        group.className = 'managed-stamp';
        const separator = node(group, 'span', '·');
        separator.className = 'managed-sep';
        separator.setAttribute('aria-hidden', 'true');
        const clock = [stamp.getHours(), stamp.getMinutes(), stamp.getSeconds()]
          .map(value => String(value).padStart(2, '0')).join(':');
        const time = node(group, 'time', clock);
        time.className = 'managed-time';
        time.dateTime = line.createdAt;
        time.title = stamp.toLocaleString(undefined, { dateStyle: 'full', timeStyle: 'long' });
      }
      if (line.role === 'tool' && line.output && !line.failed) {
        const details = node(log, 'details');
        details.dataset.key = view.generation + '/' + line.sequence;
        details.open = expanded.has(details.dataset.key);
        node(details, 'summary', line.text);
        node(details, 'pre', line.output);
      } else {
        node(log, 'pre', line.failed ? 'Failed · ' + line.text : line.text);
        if (line.output) node(log, 'pre', line.output);
      }
    }
    if (changed && view.messages.length) {
      requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
    } else {
      log.scrollTop = scrollTop;
    }
  }
  function queueButton(parent, text, label, handler) {
    const button = node(parent, 'button', text);
    button.setAttribute('aria-label', label);
    button.onclick = handler;
    return button;
  }
  function paintQueue(blocked) {
    const items = state?.queue || [];
    const paused = state?.queuePaused;
    const signature = JSON.stringify([state?.generation, paused, items.map(item => item.id)]);
    if (signature !== lastQueue) {
      lastQueue = signature;
      box.replaceChildren();
      box.hidden = !items.length;
      box.classList.toggle('paused', Boolean(paused));
      if (!items.length) return;
      const header = node(box, 'header');
      const heading = paused === 'emergency' ? 'Team stopped'
        : paused ? (paused === 'interrupt' ? 'Paused after interrupt' : 'Paused after error') : 'Queued';
      node(header, 'span', heading + ' (' + items.length + ')').setAttribute('role', 'status');
      if (paused === 'emergency') {
        for (const item of items) node(box, 'div', item.text);
        return;
      }
      if (paused) {
        queueButton(header, 'Send next', 'Send next', () => command('send_next')).className = 'send-next';
      }
      const clear = paused ? 'Discard all' : 'Clear all';
      queueButton(header, clear, clear, () => command('queue_clear'));
      const list = node(box, 'ol');
      items.forEach((entry, index) => {
        const row = node(list, 'li');
        const number = index + 1;
        node(row, 'span', number + '.').setAttribute('aria-hidden', 'true');
        const text = node(row, 'span', entry.text);
        text.title = entry.text;
        queueButton(row, 'Edit', 'Edit follow-up ' + number, () => {
          if (input.value && !confirm('Replace your draft with this queued message?')) return;
          command('queue_remove', { item: entry.id }, entry.text);
        });
        queueButton(row, '×', 'Remove follow-up ' + number, () => command('queue_remove', { item: entry.id }));
      });
    }
    for (const button of box.querySelectorAll('button')) {
      button.disabled = blocked || (button.classList.contains('send-next') && state.state !== 'idle');
    }
  }
  function command(action, fields = {}, edit = null) {
    if (!owner || !state || pending) return;
    const payload = { version: 1, generation: state.generation, revision: state.revision,
      id: crypto.randomUUID(), action, ...fields };
    if (send({ managed: payload })) pending = { action, edit };
    else notify('Disconnected. Check the conversation before sending again.');
    paint();
  }
  stop.onclick = () => command('interrupt');
  form.onsubmit = event => {
    event.preventDefault();
    sendDraft(submit);
  };
  secondary.onclick = () => sendDraft(secondary);
  function sendDraft(control) {
    if (!control.disabled && !control.hidden && input.value.trim()) {
      command(control.dataset.action, { text: input.value });
    }
  }
  input.onkeydown = event => {
    if (event.ctrlKey && event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      if (!event.repeat) form.requestSubmit();
    }
  };
  function paint() {
    const item = state?.requests?.[0];
    const idle = state?.state === 'idle';
    const working = state?.state === 'working';
    const blocked = !owner || Boolean(pending) || (!idle && !working);
    const count = state?.queue?.length || 0;
    claim.hidden = owner || !state;
    stop.hidden = state?.state !== 'working';
    stop.disabled = blocked || state?.interrupting;
    input.disabled = blocked;
    const canSteer = working && state.capabilities?.includes('steer');
    const steerPrimary = canSteer && turnAction === 'steer';
    const queueFull = count >= 10;
    const steerBlocked = Boolean(item || state?.interrupting || state?.incident);
    const primaryAction = !working ? 'send' : steerPrimary ? 'steer' : 'queue';
    paintAction(submit, primaryAction, blocked || (steerPrimary ? steerBlocked : working && queueFull));
    secondary.hidden = !canSteer;
    paintAction(secondary, steerPrimary ? 'queue' : 'steer', blocked || (steerPrimary ? queueFull : steerBlocked));
    input.placeholder = !working ? 'Message agent' : !owner ? (canSteer ? 'Take control to send a follow-up' : 'Take control to queue follow-up')
      : steerPrimary ? (item ? 'Answer the request before steering' : 'Steer the current turn…')
      : queueFull ? 'Queue full (10 messages)' : count ? 'Queue another follow-up…'
      : canSteer ? 'Queue follow-up (or Steer current turn)…' : 'Queue follow-up (sends when idle)';
    submit.classList.toggle('queue-submit', working);
    submit.setAttribute('aria-keyshortcuts', 'Control+Enter');
    paintQueue(blocked);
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
        if (item.kind === 'input' && !item.choices?.length) {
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
  function paintAction(button, action, disabled) {
    const label = { queue: 'Queue', steer: 'Steer', send: state?.incident ? 'Retry' : 'Send' }[action];
    const tooltip = { queue: 'Send after the current turn finishes', steer: 'Inject into the current turn now' }[action];
    button.dataset.action = action;
    if (button.textContent !== label) button.textContent = label;
    if (tooltip) button.dataset.tooltip = tooltip;
    else delete button.dataset.tooltip;
    button.disabled = disabled;
  }
  paint();
  return {
    get inputReady() { return !input.disabled; },
    setTurnAction(value) {
      const action = value === 'steer' ? 'steer' : 'queue';
      if (turnAction === action) return;
      turnAction = action;
      if (owner) send({ managedTurnAction: turnAction });
      paint();
    },
    ownership(value) {
      owner = value;
      if (owner) send({ managedTurnAction: turnAction });
      paint();
    },
    disconnect() {
      if (pending) notify('Delivery unknown. Check the conversation before sending again.');
      pending = null;
      owner = false;
      state = { ...state, state: 'offline' };
      paint();
    },
    receive(view, result) {
      const focus = result && pending && (pending.action === 'steer'
        || (result === 'queued' && (pending.edit !== null || pending.action === 'queue')));
      if (result) {
        if (result === 'queued' && pending) {
          if (pending.edit !== null) input.value = pending.edit;
          else if (['send', 'queue', 'steer'].includes(pending.action)) input.value = '';
        }
        if (result !== 'queued') notify('Agent request ' + result + '. Check the current state before retrying.');
        pending = null;
      }
      if (view) {
        if (state?.generation === view.generation && state.revision > view.revision) return;
        if (state?.generation === view.generation) {
          const rejected = new Set(state.messages?.filter(line => line.rejected).map(line => line.steer));
          if (view.messages.some(line => line.steer && line.rejected && !rejected.has(line.steer))) {
            notify('Steer not delivered. Resend or queue if needed.');
          }
        }
        state = view;
        paintConversation(view);
      }
      paint();
      if (focus && !input.disabled) input.focus();
    },
  };
}
