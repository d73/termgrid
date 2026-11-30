const REPORT_INTERVAL_MS = 30_000;
const MAX_PANES = 32;
const MAX_QUEUED_REPORTS = 96;

export function startBrowserDiagnostics(send, getPaneCount) {
  const pageId = Array.from(crypto.getRandomValues(new Uint8Array(8)),
    byte => byte.toString(16).padStart(2, '0')).join('');
  const queue = [];
  const failedUntil = new Map();
  let draining = false;

  async function drain() {
    while (queue.length) {
      const report = queue.shift();
      if (performance.now() < (failedUntil.get(report.event) ?? 0)) continue;
      try {
        await send(report);
      } catch {
        // Drop this report and briefly suppress this event type, including queued reports.
        failedUntil.set(report.event, performance.now() + REPORT_INTERVAL_MS);
      }
    }
    draining = false;
  }

  function report(event, details = {}, timestamp = Date.now()) {
    if (queue.length >= MAX_QUEUED_REPORTS || performance.now() < (failedUntil.get(event) ?? 0)) return;
    queue.push({
      event,
      timestamp: new Date(timestamp).toISOString(),
      pageId,
      paneCount: Math.min(getPaneCount(), MAX_PANES),
      ...details,
    });
    if (!draining) {
      draining = true;
      setTimeout(drain, 0);
    }
  }

  report('renderer_startup');

  if (globalThis.PerformanceObserver?.supportedEntryTypes?.includes('longtask')) {
    let visibleSince = document.visibilityState === 'visible' ? performance.now() : Infinity;
    let nextLongTask = 0;
    const observer = new PerformanceObserver(entries => {
      const now = performance.now();
      if (document.visibilityState !== 'visible' || now < nextLongTask) return;
      let longest;
      for (const entry of entries.getEntries()) {
        if (entry.startTime < visibleSince || entry.duration < 50) continue;
        if (!longest || entry.duration > longest.duration) longest = entry;
      }
      if (!longest) return;
      nextLongTask = now + REPORT_INTERVAL_MS;
      report('long_task', { durationMs: Math.min(Math.round(longest.duration), 3_600_000) },
        performance.timeOrigin + longest.startTime);
    });
    try {
      observer.observe({ type: 'longtask' });
      document.addEventListener('visibilitychange', () => {
        visibleSince = document.visibilityState === 'visible' ? performance.now() : Infinity;
      });
    } catch { /* Renderer events remain available if long-task observation fails. */ }
  }

  return report;
}
