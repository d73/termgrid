import { openTeams } from './teams.js';
import { DraftStore } from './team-wizard.js';
import { ServerTransport } from './transport.js';

const transport = new ServerTransport();
let presence;
const error = document.querySelector('[role=alert]');
async function open(build) {
  error.textContent = '';
  try {
    await transport.bootstrap();
    presence ??= transport.connectPresence();
    await openTeams(transport, build);
  } catch (err) {
    error.textContent = err.message;
  }
}

document.querySelector('#new-team').onclick = () => open(true);
document.querySelector('#saved-teams').onclick = () => open(false);
open(!new DraftStore().read());
