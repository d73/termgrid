const connectionErrorMessage = 'Connection to termgrid was lost. Restart the app, then reload. (E_CONNECTION)';
const maxErrorLine = 119;

export function formatError(headline, ...details) {
  const lines = [];
  for (const part of [headline, ...details]) {
    for (let line of String(part).split(/\r\n?|\n/)) {
      line = line.replace(/^\t+/, '');
      while (line.length) {
        const indent = lines.length ? '\t' : '';
        let end = maxErrorLine - indent.length;
        if (line.length > end) {
          const lastSpace = line.lastIndexOf(' ', end - 1);
          if (lastSpace > 0) end = lastSpace + 1;
          else if (/^[\uDC00-\uDFFF]$/.test(line[end])) end -= 1;
        }
        lines.push(indent + line.slice(0, end));
        line = line.slice(end);
      }
    }
  }
  return lines.join('\n');
}

// Same-origin transport; the session token stays in memory and never enters a URL.
export class ServerTransport {
  constructor(onError, onSessionChange) {
    this.onSessionChange = onSessionChange;
    this.sessionChanged = false;
    this.transitionPending = false;
    this.missedHeartbeats = 0;
    this.token = null;
    this.onError = onError;
  }

  async request(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.method && options.method !== 'GET') {
      headers.set('Content-Type', 'application/json');
      headers.set('X-Termgrid-Token', this.token);
    }
    const response = await fetch(path, { ...options, headers, cache: 'no-store' });
    if (!response.ok) {
      let detail = {};
      try { detail = await response.json(); } catch { /* use an actionable generic error */ }
      const body = detail?.detail;
      const code = body?.code || detail?.code || 'E_REQUEST';
      const message = String((typeof body === 'string' ? body : body?.message)
        || detail?.error || `Request failed (HTTP ${response.status}).`);
      const action = body?.action || detail?.action || (code === 'layout_conflict'
        ? 'Reload this page to get the current layout.' : 'Retry the action.');
      const nextStep = `${action} (${code})`;
      const error = new Error(message.includes('\n') || message.length + nextStep.length >= maxErrorLine
        ? formatError(message, nextStep) : `${message} ${nextStep}`);
      error.status = response.status;
      error.code = code;
      throw error;
    }
    return response.json();
  }

  async bootstrap(options, adoptWorkspace = false) {
    const original = this.token;
    const data = await this.request('/api/bootstrap', options);
    if (!data.sessionToken) throw new Error('Session token missing. Restart termgrid. (E_SESSION)');
    if (original !== this.token && data.sessionToken !== this.token) {
      throw new Error('Discarding a response from the previous team.');
    }
    const sameHost = data.workspaceInstance && this.workspaceInstance === data.workspaceInstance;
    // Only the Builder that completed the transition may adopt the new team.
    if (sameHost && adoptWorkspace) this.token = data.sessionToken;
    if (sameHost && this.token !== data.sessionToken && this.keepBuilder?.()) {
      throw new Error('The previous team has closed.');
    }
    this.workspaceInstance = data.workspaceInstance;
    // Never use a new layout's credentials with the old window's pane IDs.
    if (this.token && data.sessionToken !== this.token) {
      if (!this.sessionChanged) {
        this.sessionChanged = true;
        this.onSessionChange?.(data.managedTeam, data.notice);
      }
      throw new Error('Session changed. Reloading TermGrid. (E_SESSION)');
    }
    this.token = data.sessionToken;
    delete data.sessionToken;
    return data;
  }

  async saveSettings(settings, revision) {
    return this.request('/api/settings', { method: 'PUT', body: JSON.stringify({ settings, revision }) });
  }

  async action(id, action) {
    if (!['start', 'stop', 'restart'].includes(action)) throw new Error('Invalid pane action. (E_PANE_ACTION)');
    return this.request(`/api/panes/${encodeURIComponent(id)}/${action}`, {
      method: 'POST', body: '{}',
    });
  }

  async createLayoutPane(options, revision) {
    return this.request('/api/panes', { method: 'POST', body: JSON.stringify({ ...options, revision }) });
  }

  async updateLayoutPane(id, options, revision) {
    return this.request(`/api/panes/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ ...options, revision }) });
  }

  // The transition poll owns error reporting until the replacement view takes over.
  get changingSession() {
    return this.transitionPending || this.sessionChanged;
  }

  async checkHeartbeat(clientId) {
    try {
      await this.heartbeat(clientId);
      this.missedHeartbeats = 0;
    } catch {
      if (this.changingSession) this.missedHeartbeats = 0;
      else if (++this.missedHeartbeats === 5) this.onError(connectionErrorMessage);
    }
  }

  async heartbeat(clientId) {
    try {
      return await this.request('/api/heartbeat', {
        method: 'POST', body: JSON.stringify({ clientId }), signal: AbortSignal.timeout(2500),
      });
    } catch (error) {
      if (error.status === 403) await this.bootstrap({ signal: AbortSignal.timeout(2500) });
      throw error;
    }
  }

  async reportDiagnostics(report) {
    await this.request('/api/diagnostics', {
      method: 'POST', body: JSON.stringify(report), signal: AbortSignal.timeout(3000),
    });
  }

  #connectSocket(path, ticketBody, connectionError, { onOpen, onClose, onMessage, onUnavailable } = {}) {
    let socket;
    let timer;
    let closed = false;
    let reconnect = true;
    let failures = 0;
    const setReconnect = enabled => { reconnect = enabled; };
    const retry = () => {
      if (closed || !reconnect) return;
      failures += 1;
      if (ticketBody.purpose === 'presence' && this.changingSession) failures = 0;
      if (failures >= 5) {
        onUnavailable?.();
        this.onError(connectionError);
      } else timer = setTimeout(connect, 1000);
    };
    const connect = async () => {
      try {
        const { ticket } = await this.request('/api/ws-ticket', {
          method: 'POST', body: JSON.stringify(ticketBody),
        });
        if (closed) return;
        const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        socket = new WebSocket(protocol + "//" + location.host + path + "?ticket=" + encodeURIComponent(ticket));
        socket.addEventListener('open', () => { failures = 0; onOpen?.(); });
        socket.addEventListener('close', () => { onClose?.(); retry(); });
        if (onMessage) {
          socket.binaryType = 'arraybuffer';
          socket.addEventListener('message', event => onMessage(event, setReconnect));
        }
      } catch { retry(); }
    };
    connect();
    return {
      send(data) {
        if (closed || socket?.readyState !== WebSocket.OPEN) return false;
        socket.send(data);
        return true;
      },
      close() { closed = true; clearTimeout(timer); socket?.close(); },
    };
  }

  connectPresence(onTeamAction) {
    const { close } = this.#connectSocket(
      '/ws/presence', { purpose: 'presence' },
      connectionErrorMessage,
      { onMessage: event => {
        const frame = JSON.parse(event.data);
        if (frame.type === 'team_action') onTeamAction?.(frame.action);
        if (frame.type === 'restart_countdown') window.showRestartNotice(frame);
      } },
    );
    return { close };
  }

  connect(id, onData, onOpen, onExit, onOwnership, onReplayEnd = () => {}, onStarted = () => {},
    onQuotaPause = () => {}, onUnavailable, onManaged = () => {}) {
    return this.#connectSocket(
      '/ws/term/' + encodeURIComponent(id), { paneId: id },
      'Terminal connection was lost. Restart termgrid, then reload. (E_TERMINAL_CONNECTION)',
      { onOpen, onUnavailable, onClose: () => { onOwnership(false); onManaged(null, null); }, onMessage: (event, setReconnect) => {
        if (typeof event.data !== 'string') onData(new Uint8Array(event.data));
        else {
          try {
            const frame = JSON.parse(event.data);
            if (Object.hasOwn(frame, 'exit')) { setReconnect(false); onExit(frame.exit); }
            if (frame.started === true) { setReconnect(true); onStarted(); }
            if (typeof frame.inputOwner === 'boolean') onOwnership(frame.inputOwner);
            if (frame.replayEnd === true) onReplayEnd();
            if (Object.hasOwn(frame, 'quotaPause')) onQuotaPause(frame.quotaPause);
            if (frame.managed || frame.managedResult) onManaged(frame.managed, frame.managedResult);
          } catch { this.onError('Invalid terminal message. Restart termgrid. (E_TERMINAL_FRAME)'); }
        }
      } },
    );
  }
}
