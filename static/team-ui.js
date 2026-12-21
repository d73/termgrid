const providers = { claude: 'Claude', codex: 'Codex', agy: 'Agy' };
const esc = (value) =>
  String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
function icon(ai) {
  const badge = ai === 'agy' ? 'antigravity' : ai === 'claude' ? 'claude' : 'codex';
  return `<span class="avatar ${badge}"><img alt="" src="/static/assets/badges/${badge}.svg"></span>`;
}
const option = (value, label, selected) =>
  `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(label)}</option>`;
const button = (action, label, cls = '', extra = '') =>
  `<button data-do="${action}" class="${cls}" ${extra}>${esc(label)}</button>`;
export { providers, esc, icon, option, button };
