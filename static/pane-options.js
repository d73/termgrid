// Shared pane choices for the Add pane dialog and empty-workspace launchpad.
const AGENTS = [
  { kind: 'agent', id: 'claude', label: 'Claude' },
  { kind: 'agent', id: 'antigravity', label: 'Agy' },
  { kind: 'agent', id: 'codex', label: 'Codex' },
];

export function paneChoices(state) {
  const choices = state?.profile === 'generic' ? [] : AGENTS.map(choice => ({ ...choice }));
  const running = new Set((state?.panes || [])
    .filter(pane => pane.status === 'running')
    .map(pane => pane.shellType || pane.shellConfig?.shell)
    .filter(Boolean));
  for (const shell of state?.shells || []) {
    if (state?.profile === 'generic' || running.has(shell.id)) {
      choices.push({ kind: 'shell', id: shell.id, label: shell.label });
    }
    if (shell.id === 'cmd') choices.push({ kind: 'other', id: 'other', label: 'Other' });
  }
  return choices;
}
