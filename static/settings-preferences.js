const allowed = {
  theme: v => ['system', 'light', 'dark'].includes(v),
  terminalPalette: v => ['dark-slate', 'match-app', 'high-contrast', 'light'].includes(v),
  fontFamily: v => ['Consolas', 'Cascadia Mono', 'JetBrains Mono', 'Fira Code', 'monospace'].includes(v),
  fontSize: v => Number.isInteger(v) && v >= 10 && v <= 32,
  cursorStyle: v => ['block', 'bar', 'underline'].includes(v),
  cursorBlink: v => typeof v === 'boolean',
  scrollback: v => Number.isInteger(v) && v >= 100 && v <= 100000,
  copyOnSelection: v => typeof v === 'boolean',
  confirmExit: v => typeof v === 'boolean',
  saveLayoutOnEdit: v => typeof v === 'boolean',
  multilinePasteGuard: v => typeof v === 'boolean',
  rightClick: v => ['menu', 'paste'].includes(v),
  attentionAlert: v => ['mute', 'visual', 'bell'].includes(v),
};

export function preferences(settings) {
  return Object.fromEntries(Object.keys(allowed).filter(key => Object.hasOwn(settings, key)).map(key => [key, settings[key]]));
}

export function validatePreferences(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || value.version !== 1 || !value.preferences || typeof value.preferences !== 'object' || Array.isArray(value.preferences)) throw new Error('Invalid settings file.');
  // Older exports included a layout preference. Import their remaining settings.
  const entries = Object.entries(value.preferences).filter(([key]) => key !== 'preset');
  if (!entries.length || entries.some(([key, item]) => !Object.hasOwn(allowed, key) || !allowed[key](item))) throw new Error('Settings file contains an unknown or invalid value.');
  return Object.fromEntries(entries);
}
