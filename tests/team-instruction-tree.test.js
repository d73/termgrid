import test from 'node:test';
import assert from 'node:assert/strict';
import { instructions, editInstructions } from '../static/team-instructions.js';
import { AGREEMENT_TAB, CUSTOM, FLAT } from '../static/team-model.js';

function fixture(leader) {
  const rows = ['Iris', 'Atlas', 'Nova', 'Finn', 'Lee'].map((name) => ({ name, title: 'Reviewer', ai: 'codex' }));
  return { leader, rows, team: 'Delivery', preview: [], tab: AGREEMENT_TAB, agreement: 'Shared' };
}

const order = (state) => [...instructions(state).matchAll(/data-index="(-?\d+)"/g)].map((m) => Number(m[1]));

test('agreement stays first and the chosen lead precedes the roster', () => {
  const state = fixture(FLAT);
  assert.deepEqual(order(state), [-1, 0, 1, 2, 3, 4]);
  state.leader = 3;
  assert.deepEqual(order(state), [-1, 3, 0, 1, 2, 4]);
});

test('reporting groups retain separate boundaries and original editor indices', () => {
  const state = fixture(CUSTOM);
  state.groups = [
    { name: 'Quality', id: -3, manager: -4 },
    { name: 'R&D <Team>', id: -4, manager: 2 },
  ];
  [-3, -4, -1, -3, -4].forEach((manager, i) => (state.rows[i].manager = manager));
  assert.deepEqual(order(state), [-1, 2, 1, 4, 0, 3]);
  const html = instructions(state);
  assert.match(html, /R&amp;D &lt;Team&gt;[\s\S]*?Atlas[\s\S]*?Lee[\s\S]*?<\/section>[\s\S]*?Quality[\s\S]*?Iris/);
  state.tab = 0;
  editInstructions(state, 'Review releases');
  assert.equal(state.rows[0].instructions, 'Review releases');
  assert.equal(state.rows[2].instructions, undefined);
  assert.equal(state.agreement, 'Shared');
  assert.match(instructions(state), /aria-pressed="true" aria-label="Iris"/);
});
