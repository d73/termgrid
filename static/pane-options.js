export function paneChoices(state) {
  return state.catalog || [];
}

export function suggestPaneName(panes, label) {
  const existing = new Set(panes.map(pane => pane.title.trim().toLowerCase()));
  let candidate = label.slice(0, 80);
  for (let number = 2; existing.has(candidate.toLowerCase()); number += 1) {
    const suffix = ` ${number}`;
    candidate = label.slice(0, 80 - suffix.length) + suffix;
  }
  return candidate;
}
