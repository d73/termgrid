import { showModal } from './modal.js';

export function createConfirmAction(dialog, { showNotice }) {
  function confirmAction(title, message, action, {
    destructiveLabel, enterConfirms = false, ignoreComposing = false, decorate,
  } = {}) {
    dialog.querySelector('.dialog-title').textContent = title;
    dialog.querySelector('.dialog-body').textContent = message;
    const confirm = dialog.querySelector('.dialog-actions [value="confirm"]');
    const cancel = dialog.querySelector('.dialog-actions [value="cancel"]');
    const restore = decorate?.(confirm, cancel);
    const onKeydown = event => {
      if (event.key === 'Enter' && !(ignoreComposing && event.isComposing) && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        dialog.querySelector('form').requestSubmit(confirm);
      }
    };
    if (enterConfirms) dialog.addEventListener('keydown', onKeydown);
    if (destructiveLabel) {
      confirm.textContent = destructiveLabel;
      confirm.classList.add('destructive-action');
    }
    showModal(dialog, async result => {
      dialog.removeEventListener('keydown', onKeydown);
      restore?.();
      if (result === 'confirm') {
        try { await action(); }
        catch (error) { showNotice(error.message || 'Action failed. Try again. (E_ACTION)'); }
      }
    }, destructiveLabel ? cancel : null);
  }

  return confirmAction;
}
