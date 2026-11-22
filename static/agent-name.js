// Derive a role's naming stem from configured panes; never reuse an existing identity.
// This matches the agentchattr identity-registration limit enforced by the server.
export const MAX_AGENT_NAME = 40;

export function suggestAgentName(panes, role, workspaceName) {
  const occupied = new Set(panes.map(p => p.agentName).filter(Boolean));
  for (const pane of panes) if (pane.id?.startsWith('agent-')) occupied.add(pane.id.slice(6));
  const stems = new Map();
  for (const pane of panes) {
    if (pane.role !== role || !pane.agentName) continue;
    const stem = pane.agentName.replace(/\d+$/, '');
    if (stem) stems.set(stem, (stems.get(stem) || 0) + 1);
  }
  const fallback = (workspaceName.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 22) || 'team')
    + '-' + ({ claude: 'claude', antigravity: 'agy', codex: 'codex' }[role] || role);
  const stem = [...stems].sort((a, b) => b[1] - a[1])[0]?.[0] || fallback;
  const taken = name => occupied.has(name);
  const numbered = panes.some(p => p.role === role && p.agentName && /^\d+$/.test(p.agentName.slice(stem.length)) && p.agentName.startsWith(stem));
  if (!numbered && !taken(stem)) return stem;
  let number = numbered ? 1 : 2;
  let candidate;
  do {
    const suffix = String(number++);
    candidate = `${stem.slice(0, MAX_AGENT_NAME - suffix.length)}${suffix}`;
  } while (taken(candidate));
  return candidate;
}
