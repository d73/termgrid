// Confirm when a pane placed in a workspace is open.
export function confirmExitNeeded(settings, panes) {
  if (!settings || settings.confirmExit === false || !Array.isArray(panes)) return false;
  const openIds = new Set((settings.workspaces || []).flatMap(space => Object.keys(space.layout || {})));
  return panes.some(pane => openIds.has(pane.id));
}

export function paneExitMessage(code) {
  const status = Number(code);
  if ([130, 0xc000013a, -1073741510].includes(status)) {
    return '\r\n\x1b[0mStopped by Ctrl+C. Use Restart in the header.\r\n';
  }
  return '\r\n\x1b[33mProcess exited (code ' + status + '). Use Restart in the header.\x1b[0m\r\n';
}
