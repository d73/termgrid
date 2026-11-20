// Mock-only transport for developing without creating or attaching real agents.
export const mockBootstrap = {
  token: 'mock',
  panes: [
    { id: 'launcher', title: 'Launcher', status: 'running' },
    { id: 'claude', title: 'Claude', status: 'running' },
    { id: 'agy', title: 'Agy', status: 'running' },
    ...Array.from({ length: 6 }, (_, i) => ({ id: `codex${i + 1}`, title: `Codex ${i + 1}`, status: 'running' })),
  ],
  settings: { theme: 'system', fontSize: 14, scrollback: 5000, workspaces: [] },
};

export class MockTransport {
  async bootstrap() {
    const data = structuredClone(mockBootstrap);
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
  async heartbeat() { return true; }
  connectPresence() { return { close() {} }; }
  connect(id, onData) {
    const encoder = new TextEncoder();
    const timer = setTimeout(() => onData(encoder.encode(`\x1b[36m${id}\x1b[0m · mock terminal\r\n> `)), 50);
    return { send() {}, close() { clearTimeout(timer); } };
  }
}
