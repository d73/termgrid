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
export function iconButton(action, label, path, style = '') {
  return `<button type="button" data-do="${action}" class="team-icon ${style}" aria-label="${esc(label)}" title="${esc(label)}">
    <svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></button>`;
}

export { providers, esc, icon, option, button };
