export function confirmExitNeeded(settings, panes) {
  if (!settings || settings.confirmExit === false || !Array.isArray(panes)) return false;
  const openIds = new Set((settings.workspaces || []).flatMap(space => Object.keys(space.layout || {})));
  return panes.some(pane => pane.id === 'launcher' || openIds.has(pane.id));
}
