import { AGREEMENT_TAB, hierarchy, HUMAN_MANAGER } from './team-model.js';
import { button, esc, icon } from './team-ui.js';

export function instructionTree(state) {
  const { node, children, manager } = hierarchy(state);
  const selected = (id) => id === state.tab ? 'on' : '';
  const attrs = (id) => `data-index="${id}" aria-pressed="${id === state.tab}"`;
  const agreement = button('member', 'Team agreement', selected(AGREEMENT_TAB), attrs(AGREEMENT_TAB));
  function agent(id) {
    const row = node(id);
    return `<button data-do="member" class="${selected(id)}" ${attrs(id)} aria-label="${esc(row.name)}">
      ${icon(row.ai)}<span>${esc(row.name)}</span><small>${esc(row.title)}</small></button>`;
  }
  function branch(id) {
    const direct = children(id);
    const members = id < 0 ? direct.filter((j) => j >= 0) : [];
    const reports = id < 0 ? [...direct.filter((j) => j < 0), ...members.flatMap(children)] : direct;
    const name = esc(node(id).name);
    const body = id < 0
      ? `<section role="group" aria-label="${name}"><b>${name}</b>${members.map(agent).join('')}</section>`
      : agent(id);
    const parent = manager(id);
    const label = parent >= 0 && manager(parent) < HUMAN_MANAGER
      ? `<small>Reports to ${esc(node(parent).name)}</small>` : '';
    return `<li>${label}${body}${reports.length ? `<ul>${reports.map(branch).join('')}</ul>` : ''}</li>`;
  }
  return `<aside class="instruction-tree" aria-label="Team instructions">${agreement}
    <ul>${children(HUMAN_MANAGER).map(branch).join('')}</ul></aside>`;
}
