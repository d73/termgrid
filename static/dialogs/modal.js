// Reset before the close callback, which may immediately open another dialog.
export function showModal(dialog, onClose, focus) {
  dialog.returnValue = '';
  dialog.addEventListener('close', () => {
    const result = dialog.returnValue;
    dialog.returnValue = '';
    dialog.classList.remove('restart-confirm', 'add-pane-dialog', 'settings-dialog');
    dialog.querySelector('form').noValidate = false;
    const body = dialog.querySelector('.dialog-body');
    body.hidden = false;
    body.className = 'dialog-body';
    dialog.querySelector('.dialog-actions').hidden = false;
    for (const [value, label] of [['cancel', 'Cancel'], ['confirm', 'Confirm']]) {
      const control = dialog.querySelector('.dialog-actions [value="' + value + '"]');
      control.hidden = control.disabled = false;
      control.classList.remove('icon-button', 'primary-action', 'destructive-action', 'settings-save');
      control.removeAttribute('aria-label');
      control.removeAttribute('title');
      control.textContent = label;
    }
    onClose(result);
  }, { once: true });
  if (dialog.dataset.inline) dialog.show();
  else dialog.showModal();
  focus?.focus();
}

export function closeModal(dialog, result) {
  dialog.close(result);
}
