import { button, svgIcon } from '../dom.js';
import { paneName } from '../workspace-store.js';

export function createConfirmRestart(dialog, { paneAction, confirmAction }) {
  function confirmRestart(pane) {
    confirmAction(`Restart pane “${paneName(pane)}”?`, '', () => paneAction(pane, 'restart'), {
      enterConfirms: true,
      ignoreComposing: true,
      decorate(confirm, cancel) {
        const body = dialog.querySelector('.dialog-body');
        body.hidden = true;
        dialog.classList.add('restart-confirm');
        for (const [control, label, icon] of [[cancel, 'Cancel restart', 'close'], [confirm, 'Restart pane', 'check']]) {
          control.classList.add('icon-button');
          control.setAttribute('aria-label', label);
          control.title = label;
          control.replaceChildren(svgIcon(icon));
        }
        confirm.classList.add('primary-action');
      },
    });
  }

  return confirmRestart;
}
