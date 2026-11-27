// Shared pane choices for the Add pane dialog and empty-workspace launchpad.
const AGENTS = [
  { kind: 'agent', id: 'claude', label: 'Claude' },
  { kind: 'agent', id: 'antigravity', label: 'Agy' },
  { kind: 'agent', id: 'codex', label: 'Codex' },
];

export function agentLabel(role) {
  return AGENTS.find(agent => agent.id === role)?.label;
}

export function paneChoices(state) {
  const choices = [];
  const running = new Set((state?.panes || [])
    .filter(pane => pane.status === 'running')
    .map(pane => pane.shellType || pane.shellConfig?.shell)
    .filter(Boolean));
  const shells = [...(state?.shells || [])].sort((a, b) => {
    const rank = id => id === 'cmd' ? 0 : id === 'powershell' ? 1 : 2;
    return rank(a.id) - rank(b.id) || a.label.localeCompare(b.label);
  });
  for (const shell of shells) {
    if (state?.profile === 'generic' || running.has(shell.id)) {
      choices.push({ kind: 'shell', id: shell.id, label: shell.label });
    }
  }
  if (state?.profile !== 'generic') choices.push(...AGENTS.map(choice => ({ ...choice })).sort((a, b) => a.label.localeCompare(b.label)));
  if ((state?.shells || []).some(shell => shell.id === 'cmd')) choices.push({ kind: 'other', id: 'other', label: 'Other' });
  return choices;
}
