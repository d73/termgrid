import { openTeams } from './teams.js';
import { ServerTransport } from './transport.js';

const transport = new ServerTransport();
const failure = document.querySelector('.builder-home');
async function open() {
  failure.hidden = true;
  try {
    await transport.bootstrap();
    await openTeams(transport, false);
  } catch (err) {
    failure.querySelector('[role=alert]').textContent = err.message;
    failure.hidden = false;
  }
}

document.querySelector('#retry-builder').onclick = open;
document.addEventListener('close', event => {
  if (event.target.matches?.('.team-wizard')) open();
}, true);
open().finally(() => window.suitePacks?.pageReady?.());
