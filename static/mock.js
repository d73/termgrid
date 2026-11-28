// Mock-only transport for developing without creating or attaching real agents.
export const mockBootstrap = {
  token: 'mock',
  replayBoundary: true,
  panes: [
    { id: 'claude', title: 'Claude', status: 'running' },
    { id: 'agy', title: 'Agy', status: 'running' },
    ...Array.from({ length: 6 }, (_, i) => ({ id: `codex${i + 1}`, title: `Codex ${i + 1}`, status: 'running' })),
    { id: 'cmd', title: 'cmd', shellType: 'cmd', status: 'running' },
  ],
  shells: [{ id: 'cmd', label: 'Command Prompt' }, { id: 'powershell', label: 'PowerShell' }],
  defaultCwd: 'C:\\Projects',
  currentCwd: 'C:\\Projects',
  settings: { theme: 'system', fontSize: 14, scrollback: 5000, workspaces: [] },
  settingsDefaults: { theme: 'system', fontSize: 14, fontFamily: 'Consolas', terminalPalette: 'dark-slate', cursorStyle: 'block', cursorBlink: true, scrollback: 5000, confirmExit: true, copyOnSelection: false, multilinePasteGuard: false, rightClick: 'menu', attentionAlert: 'mute' },
};

export class MockTransport {
  async bootstrap() {
    const data = structuredClone(mockBootstrap);
    if (new URLSearchParams(location.search).get('profile') === 'generic') {
      data.profile = 'generic';
      data.panes = [];
      data.shells = [{ id: 'cmd', label: 'Command Prompt' }, { id: 'powershell', label: 'PowerShell' }];
      data.defaultCwd = 'C:\\Projects';
    }
    try {
      const saved = localStorage.getItem('termgrid-mock-settings');
      if (saved) data.settings = JSON.parse(saved);
    } catch { /* mock starts fresh if local storage is unavailable */ }
    return data;
  }
  async saveSettings(settings) {
    localStorage.setItem('termgrid-mock-settings', JSON.stringify(settings));
    return true;
  }
  async action() { return true; }
  async createPane(role, name) {
    const identity = name.toLowerCase();
    return { pane: { id: `agent-${identity}`, title: identity, agentName: identity,
      displayName: name === identity ? null : name, role, status: 'stopped',
      agentConfig: { autoStart: true } } };
  }
  async updateAgent(id, { name }) {
    return { pane: { id, displayName: name } };
  }
  async createShell(options) {
    return { pane: { id: `shell-${crypto.randomUUID()}`, title: options.name, role: 'shell', status: 'stopped', shellConfig: options } };
  }
  async updateShell(id, options) { return { pane: { id, title: options.name, shellConfig: options } }; }
  async heartbeat() { return true; }
  connectPresence() { return { close() {} }; }
  connect(id, onData, onOpen, onExit, onOwnership, onReplayEnd = () => {}) {
    const encoder = new TextEncoder();
    const testFlood = new URLSearchParams(location.search).get('testFlood') === '1';
    const testReplay = new URLSearchParams(location.search).get('testReplay') === '1';
    let listener;
    if (testFlood) {
      window.__termgridMockConnections ||= {};
      window.__termgridMockConnections[id] = (window.__termgridMockConnections[id] || 0) + 1;
      listener = event => {
        if (event.detail?.id === id) onData(new Uint8Array(event.detail.size));
      };
      window.addEventListener('termgrid-mock-output', listener);
    }
    const timer = setTimeout(() => {
      onOpen();
      if (testReplay && id === 'claude') onData(encoder.encode('\x1b]10;?\x07\x1b]11;?\x07'));
      onReplayEnd();
      if (testReplay && id === 'claude') onData(encoder.encode('\x1b]10;?\x07\x1b]11;?\x07'));
      onData(encoder.encode(`\x1b[36m${id}\x1b[0m · mock terminal\r\n> `));
    }, 50);
    return { send(data) {
      if (testReplay && id === 'claude' && data instanceof Uint8Array) {
        window.__termgridReplayReplies ||= [];
        window.__termgridReplayReplies.push(new TextDecoder().decode(data));
      }
    }, close() {
      clearTimeout(timer);
      if (listener) window.removeEventListener('termgrid-mock-output', listener);
    } };
  }
}
