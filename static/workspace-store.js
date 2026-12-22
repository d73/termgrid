import { addRetiled, removeRetiled } from './grid.js';

export const store = {
  state: undefined,
  reportDiagnostics: undefined,
  selected: 0,
  layoutWrites: Promise.resolve(),
  layoutConflict: undefined,
  savedSettings: undefined,
  settingsGeneration: 0,
  paneLayoutPending: false,
  dragging: null,
  fitFramePending: false,
  revealedWorkspaceId: null,
  editingWorkspaceId: null,
  tooltipTarget: null,
};

export function workspace() { return store.state.settings.workspaces[store.selected]; }

export const layoutStyles = {
  'auto-retile': ['Auto-retile', 'Automatic grid with freeform resize'],
  columns: ['Columns', 'Equal-width panes with horizontal overflow'],
  rows: ['Rows', 'Equal-height panes with vertical overflow'],
};
export const workspaceMinimums = {
  minColumnWidthPx: { label: 'Min column width', defaultPx: 360, style: 'columns' },
  minRowHeightPx: { label: 'Min row height', defaultPx: 220, style: 'rows' },
};

export function layoutStyle(space = workspace()) { return space.layoutStyle ?? 'auto-retile'; }

export function addPaneToWorkspace(space, id) {
  space.layout = addRetiled(space.layout, id);
  space.maximized = null;
}
export function removePaneFromWorkspace(space, id) {
  space.layout = removeRetiled(space.layout, id);
  space.maximized = null;
}
export function paneName(pane) {
  const labels = store.state?.settings?.paneNicknames;
  const nickname = labels && Object.hasOwn(labels, pane.id) && labels[pane.id];
  return nickname && nickname !== pane.title ? nickname + ' (@' + pane.title + ')' : pane.title;
}

export const terminalFonts = ['Consolas', 'Cascadia Mono', 'JetBrains Mono', 'Fira Code', 'monospace'];
