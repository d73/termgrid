const allowed = {
  theme: v => ['system', 'light', 'dark'].includes(v),
  terminalPalette: v => ['dark-slate', 'match-app', 'high-contrast', 'light'].includes(v),
  fontFamily: v => ['Consolas', 'Cascadia Mono', 'JetBrains Mono', 'Fira Code', 'monospace'].includes(v),
  fontSize: v => Number.isInteger(v) && v >= 10 && v <= 32,
  cursorStyle: v => ['block', 'bar', 'underline'].includes(v),
  cursorBlink: v => typeof v === 'boolean',
  scrollback: v => Number.isInteger(v) && v >= 100 && v <= 100000,
  copyOnSelection: v => typeof v === 'boolean',
  showEmergencyStop: v => typeof v === 'boolean',
  suitePreferences: v => v && typeof v === 'object' && !Array.isArray(v)
    && Object.entries(v).every(([name,value]) => /^(hotkeys|composer|landing|volume|type|size|provider|(model|effort)\.[\w-]+)$/.test(name) && typeof value === 'string'),
  confirmExit: v => typeof v === 'boolean',
  multilinePasteGuard: v => typeof v === 'boolean',
  rightClick: v => ['menu', 'paste'].includes(v),
  managedTurnAction: v => v === 'queue' || v === 'steer',
  attentionAlert: v => ['mute', 'visual', 'bell'].includes(v),
};

export function preferences(settings) {
  return Object.fromEntries(Object.keys(allowed).filter(key => Object.hasOwn(settings, key)).map(key => [key, settings[key]]));
}

export function validatePreferences(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || value.version !== 1 || !value.preferences || typeof value.preferences !== 'object' || Array.isArray(value.preferences)) throw new Error('Invalid settings file.');
  const entries = Object.entries(value.preferences);
  if (!entries.length || entries.some(([key, item]) => !Object.hasOwn(allowed, key) || !allowed[key](item))) throw new Error('Settings file contains an unknown or invalid value.');
  return Object.fromEntries(entries);
}

// The suite widgets also run standalone and read these compatibility keys.
function restoreKey(key, value) {
  try {
    localStorage.setItem(key, value);
    return true;
  } catch {
    // A full or blocked browser cache must not prevent workspace startup.
    return false;
  }
}

export function restorePreferences(settings) {
  if (typeof settings.showEmergencyStop === 'boolean' &&
      restoreKey('showEmergencyStop', settings.showEmergencyStop ? 'on' : 'off')) {
    window.dispatchEvent(new Event('brake-preference'));
  }
  if (allowed.suitePreferences(settings.suitePreferences)) {
    for (const [name,value] of Object.entries(settings.suitePreferences)) {
      if (!restoreKey('suite.settings.v1.' + name, value)) continue;
      window.dispatchEvent(new CustomEvent('suite-change', {detail:name}));
    }
  }
}
