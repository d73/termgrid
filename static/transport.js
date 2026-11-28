// Same-origin transport; the session token stays in memory and never enters a URL.
export class ServerTransport {
  constructor(onError) {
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
      const message = (typeof body === 'string' ? body : body?.message) || detail?.error || `Request failed (HTTP ${response.status}).`;
      const action = body?.action || detail?.action || (code === 'layout_conflict'
        ? 'Reload this page to get the current layout.' : 'Retry the action.');
      const error = new Error(`${message} ${action} (${code})`);
      error.status = response.status;
      error.code = code;
      throw error;
    }
    return response.json();
  }

  async bootstrap() {
    const data = await this.request('/api/bootstrap');
    this.token = data.sessionToken;
    if (!this.token) throw new Error('Session token missing. Restart termgrid. (E_SESSION)');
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

  async createPane(role, name) {
    return this.request('/api/panes', { method: 'POST', body: JSON.stringify({ role, name }) });
  }

  async createLayoutPane(options, revision) {
    return this.request('/api/panes', { method: 'POST', body: JSON.stringify({ ...options, revision }) });
  }

  async updateLayoutPane(id, options, revision) {
    return this.request(`/api/panes/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify({ ...options, revision }) });
  }

  async createShell(options) {
    return this.request('/api/panes', { method: 'POST', body: JSON.stringify({ kind: 'shell', ...options }) });
  }

  async updateShell(id, options) {
    return this.request(`/api/panes/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(options) });
  }

  async updateAgent(id, options) {
    return this.request(`/api/panes/${encodeURIComponent(id)}/agent-settings`, { method: 'PUT', body: JSON.stringify(options) });
  }

  async heartbeat(clientId) {
    return this.request('/api/heartbeat', { method: 'POST', body: JSON.stringify({ clientId }) });
  }

  connectPresence() {
    let socket;
    let timer;
    let closed = false;
    let failures = 0;
    const retry = () => {
      failures += 1;
      if (closed) return;
      if (failures >= 5) this.onError('Connection to termgrid was lost. Restart the app, then reload. (E_CONNECTION)');
      else timer = setTimeout(connect, 1000);
    };
    const connect = async () => {
      try {
        const { ticket } = await this.request('/api/ws-ticket', {
          method: 'POST', body: JSON.stringify({ purpose: 'presence' }),
        });
        if (closed) return;
        const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        socket = new WebSocket(`${protocol}//${location.host}/ws/presence?ticket=${encodeURIComponent(ticket)}`);
        socket.addEventListener('open', () => { failures = 0; });
        socket.addEventListener('close', retry);
      } catch { retry(); }
    };
    connect();
    return { close() { closed = true; clearTimeout(timer); socket?.close(); } };
  }

  connect(id, onData, onOpen, onExit, onOwnership, onReplayEnd = () => {}) {
    let socket;
    let closed = false;
    let exited = false;
    let timer;
    let failures = 0;
    const retry = () => {
      failures += 1;
      if (closed || exited) return;
      if (failures >= 5) this.onError('Terminal connection was lost. Restart termgrid, then reload. (E_TERMINAL_CONNECTION)');
      else timer = setTimeout(connect, 1000);
    };
    const connect = async () => {
      try {
        const { ticket } = await this.request('/api/ws-ticket', {
          method: 'POST', body: JSON.stringify({ paneId: id }),
        });
        if (closed) return;
        const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
        const url = `${protocol}//${location.host}/ws/term/${encodeURIComponent(id)}?ticket=${encodeURIComponent(ticket)}`;
        socket = new WebSocket(url);
        socket.binaryType = 'arraybuffer';
        socket.addEventListener('open', () => { failures = 0; onOpen(); });
        socket.addEventListener('message', event => {
          if (typeof event.data !== 'string') onData(new Uint8Array(event.data));
          else {
            try {
              const frame = JSON.parse(event.data);
              if (Object.hasOwn(frame, 'exit')) { exited = true; onExit(frame.exit); }
              if (typeof frame.inputOwner === 'boolean') onOwnership(frame.inputOwner);
              if (frame.replayEnd === true) onReplayEnd();
            } catch { this.onError('Invalid terminal message. Restart termgrid. (E_TERMINAL_FRAME)'); }
          }
        });
        socket.addEventListener('close', () => {
          onOwnership(false);
          retry();
        });
      } catch { retry(); }
    };
    connect();
    return {
      send(data) { if (socket?.readyState === WebSocket.OPEN) socket.send(data); },
      close() { closed = true; clearTimeout(timer); socket?.close(); },
    };
  }
}
