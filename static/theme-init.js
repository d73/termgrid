// Runs in <head> before first paint (external file: the CSP forbids inline scripts).
(() => {
  let mode = 'system';
  try {
    const saved = localStorage.getItem('termgrid-theme');           // namespace storage keys per app
    if (['light', 'dark', 'system'].includes(saved)) mode = saved;
  } catch { /* blocked storage: fall back to the system preference */ }
  const light = mode === 'light' || (mode === 'system' && matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.dataset.theme = light ? 'day' : 'night';
})();

