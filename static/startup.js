const labels = {
  rules: { passed: 'Rules ready' },
  chatroom: { passed: 'aiChat ready' },
  sync: {
    started: 'Syncing instructions…',
    passed: 'Synced instructions',
    failed: 'Syncing instructions failed',
    timeout: 'Syncing instructions timed out',
  },
  service: { started: 'Starting TermGrid service…', passed: 'TermGrid service ready' },
  status: { unavailable: 'Startup status unavailable' },
};
const symbols = { started: '◯', passed: '✓', unavailable: '—', failed: '×', timeout: '×' };
const heading = document.querySelector('#heading');
const profile = document.querySelector('.profile');
const subtitle = document.querySelector('#subtitle');
const steps = document.querySelector('#steps');
const progress = document.querySelector('progress');
const message = document.querySelector('.message');
let lastEvent = 0;

function update(snapshot) {
  profile.textContent = snapshot.profile;
  subtitle.textContent = 'Profile: ' + snapshot.profile;
  const latest = new Map(snapshot.events.map(event => [event.stage, event]));
  const sequence = snapshot.events.at(-1)?.sequence || 0;
  if (sequence !== lastEvent) {
    lastEvent = sequence;
    const rows = [...latest].map(([stage, { outcome }]) => {
      const row = document.createElement('div');
      row.className = 'step';
      row.dataset.outcome = outcome;
      const symbol = document.createElement('span');
      symbol.textContent = symbols[outcome];
      symbol.setAttribute('aria-hidden', 'true');
      const text = document.createElement('span');
      text.textContent = labels[stage][outcome];
      row.append(symbol, text);
      return row;
    });
    steps.replaceChildren(...rows);
    const count = [...latest.values()].filter(event => event.outcome === 'passed').length;
    progress.max = latest.size + (latest.has('service') ? 0 : 1);
    progress.value = count;
  }
  if (snapshot.state === 'failed') {
    const sync = latest.get('sync')?.outcome;
    document.body.classList.add('failed');
    heading.textContent = 'Couldn’t start TermGrid';
    document.title = heading.textContent;
    progress.hidden = true;
    if (sync === 'failed' || sync === 'timeout') {
      subtitle.textContent = 'Startup stopped before launching panes';
      document.querySelector('.recovery').hidden = false;
      message.textContent = (sync === 'timeout'
        ? 'Instruction sync did not finish within 30 seconds.'
        : 'Instruction sync failed.') + ' No service or agent panes were started.';
    } else {
      message.textContent = snapshot.syncStatusUnavailable
        ? 'Instruction sync status is unavailable. TermGrid could not verify startup.'
        : 'TermGrid could not verify that the service started.';
    }
    message.setAttribute('role', 'alert');
  }
}

async function refresh() {
  try {
    const query = location.hash.startsWith('#workspace=') ? '?' + location.hash.slice(1) : '';
    const response = await fetch('snapshot' + query, { cache: 'no-store' });
    if (!response.ok) throw new Error('snapshot');
    const snapshot = await response.json();
    update(snapshot);
    if (snapshot.state === 'ready') {
      location.replace(snapshot.target + query);
      return;
    }
    if (snapshot.state === 'failed') return;
  } catch {
    message.textContent = 'Startup status is unavailable. Waiting for TermGrid…';
  }
  setTimeout(refresh, 180);
}

// Background tabs may never paint before the splash server shuts down.
if (location.hash.startsWith('#workspace=')) refresh();
else requestAnimationFrame(() => requestAnimationFrame(refresh));
