export function paneChoices(state) {
  return state.catalog || [];
}

export function paneChoiceIndex(choices, preselected) {
  return preselected === null ? -1 : choices.findIndex(choice => choice.id === preselected);
}

export function paneBadge(recipe) {
  const { colors, fillPath, strokePath, iconFile } = recipe.badge || {};
  const fallback = recipe.kind === 'shell'
    ? { icon: 'terminal', background: '#334155' }
    : { icon: 'custom' };
  if (!colors?.length) return fallback;
  const background = colors.length === 1 ? colors[0] : `linear-gradient(135deg, ${colors[0]}, ${colors[1]})`;
  if (typeof iconFile === 'string' && /^assets\/badges\/[\w-]+\.svg$/.test(iconFile)) {
    return { ...fallback, iconFile, background };
  }
  if (fillPath || strokePath) return { background, fillPath, strokePath };
  return fallback;
}

export function suggestPaneName(panes, label) {
  const existing = new Set(panes.map(pane => pane.title.trim().toLowerCase()));
  label = label.replace(/\s+/g, '') || 'Pane';
  let candidate = label.slice(0, 80);
  for (let number = 2; existing.has(candidate.toLowerCase()); number += 1) {
    const suffix = `${number}`;
    candidate = label.slice(0, 80 - suffix.length) + suffix;
  }
  return candidate;
}
