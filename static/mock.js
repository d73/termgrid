import { addRetiled, autoRetile } from './grid.js';

// Mock-only transport for developing without launching real processes.
export const mockBootstrap = {
  token: 'mock',
  providers: ['codex', 'claude', 'agy'],
  replayBoundary: true,
  panes: [
    { id: 'planner', template: 'planner', title: 'Planner', status: 'running' },
    { id: 'writer', template: 'writer', title: 'Writer', status: 'running' },
    ...Array.from({ length: 6 }, (_, i) => ({ id: `builder${i + 1}`, template: 'builder', title: `Builder ${i + 1}`, status: 'running' })),
    { id: 'cmd', template: 'cmd', title: 'cmd', status: 'running' },
  ],
  catalog: [
    { id: 'powershell', label: 'PowerShell', kind: 'shell', configurable: true },
    { id: 'cmd', label: 'cmd', kind: 'shell', configurable: true },
    { id: 'other', label: 'Other', kind: 'shell', configurable: true, other: true, autoStart: false },
    { id: 'writer', label: 'Writer', kind: 'pane' },
    { id: 'planner', label: 'Planner', kind: 'pane' },
    { id: 'builder', label: 'Builder', kind: 'pane', usesPaneName: true },
  ],
  defaultCwd: 'C:\\Projects',
  currentCwd: 'C:\\Projects',
  settings: { theme: 'system', fontSize: 14, scrollback: 5000, workspaces: [] },
  settingsDefaults: { theme: 'system', fontSize: 14, fontFamily: 'Consolas', terminalPalette: 'dark-slate', cursorStyle: 'block', cursorBlink: true, scrollback: 5000, confirmExit: true, copyOnSelection: false, multilinePasteGuard: false, rightClick: 'menu', attentionAlert: 'mute', managedTurnAction: 'queue' },
};

export class MockTransport {
  async bootstrap() {
    const data = structuredClone(mockBootstrap);
    data.chatPort = 52041;
    const generic = new URLSearchParams(location.search).get('profile') === 'generic';
    if (generic) {
      data.panes = [];
      data.catalog = data.catalog.filter(recipe => recipe.kind === 'shell');
    }
    try {
      const saved = localStorage.getItem('termgrid-mock-settings');
      if (saved) data.settings = JSON.parse(saved);
    } catch { /* mock starts fresh if local storage is unavailable */ }
    delete data.settings.preset;
    if (!data.settings.workspaces.length) {
      const workspace = (id, name, panes) => ({
        id, name, layout: autoRetile(Object.fromEntries(panes.map(pane => [pane.id, { x: 0, y: 0 }]))),
      });
      data.settings.workspaces = generic ? [workspace('workspace', 'Workspace', [])] : [
        workspace('team-a', 'Team A', data.panes.slice(0, 4)), workspace('team-b', 'Team B', data.panes.slice(4, 8)),
      ];
    }
    this.data = structuredClone(data);
    return data;
  }
  async saveSettings(settings) {
    localStorage.setItem('termgrid-mock-settings', JSON.stringify(settings));
    this.data.settings = structuredClone(settings);
    return { settings: this.data.settings };
  }
  async action() { return true; }
  async createLayoutPane({ workspaceId, workspaceName, template, name, ...options }) {
    const settings = structuredClone(this.data.settings);
    let workspace = settings.workspaces.find(item => item.id === workspaceId);
    if (!workspace) {
      workspace = { id: workspaceId, name: workspaceName, layout: {} };
      settings.workspaces.push(workspace);
      settings.activeWorkspaceId = workspaceId;
    }
    if (options.sidePane) workspace.sidePane = options.sidePane;
    const recipe = this.data.catalog.find(item => item.id === template);
    const pane = { id: crypto.randomUUID(), template, title: name, status: 'stopped' };
    if (recipe.configurable) pane.shellConfig = { ...options, shell: template };
    workspace.layout = addRetiled(workspace.layout, pane.id);
    this.data.panes.push(pane);
    return { pane, ...await this.saveSettings(settings) };
  }
  async updateLayoutPane(id, { name, template, ...options }) {
    const pane = this.data.panes.find(item => item.id === id);
    pane.title = name;
    if (template) Object.assign(pane, { template, shellConfig: { ...options, shell: template } });
    return { pane, settings: this.data.settings };
  }
  async request(path, options) {
    if (path === '/api/teams') return { directory: { teams: {}, agents: {}, groups: {} }, revision: 'mock' };
    if (path === '/api/teams/providers') return { providers: [] };
    if (path !== '/api/workspace-folders') throw new Error('Unavailable in mock mode.');
    const folder = JSON.parse(options.body).path;
    return { path: folder, parent: 'C:\\', children: ['Sample'] };
  }
  async checkHeartbeat() { return true; }
  connectPresence() { return { close() {} }; }
  connect(id, onData, onOpen, onExit, onOwnership, onReplayEnd = () => {}) {
    const encoder = new TextEncoder();
    const params = new URLSearchParams(location.search);
    const testFlood = params.get('testFlood') === '1';
    const replayMode = id === 'planner' && params.get('testReplay');
    const terminalQueries = '\x1b]10;?\x07\x1b]11;?\x07\x1b[c';
    let listener;
    if (testFlood) {
      window.__termgridMockConnections ||= {};
      window.__termgridMockConnections[id] = (window.__termgridMockConnections[id] || 0) + 1;
      listener = event => {
        if (event.detail?.id === id) onData(new Uint8Array(event.detail.size));
      };
      window.addEventListener('termgrid-mock-output', listener);
    }
    const replayListener = ({ detail }) => {
      if (typeof detail.owner === 'boolean') onOwnership(detail.owner);
      if (detail.end) onReplayEnd();
      if (detail.queries) onData(encoder.encode(terminalQueries));
    };
    let open = false;
    const timer = setTimeout(() => {
      open = true;
      onOpen();
      if (replayMode === 'manual') {
        window.addEventListener('termgrid-mock-replay', replayListener);
      } else {
        if (replayMode === '1') onData(encoder.encode(terminalQueries));
        onReplayEnd();
        if (replayMode === '1') onData(encoder.encode(terminalQueries));
      }
      onData(encoder.encode(`\x1b[36m${id}\x1b[0m · mock terminal\r\n> `));
    }, 50);
    return { send(data) {
      if (!open) return false;
      if (replayMode && data instanceof Uint8Array) {
        window.__termgridReplayReplies ||= [];
        window.__termgridReplayReplies.push(new TextDecoder().decode(data));
      }
      return true;
    }, close() {
      open = false;
      clearTimeout(timer);
      if (listener) window.removeEventListener('termgrid-mock-output', listener);
      if (replayMode === 'manual') window.removeEventListener('termgrid-mock-replay', replayListener);
    } };
  }
}
