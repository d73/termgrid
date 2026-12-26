import { svgIcon } from '../dom.js';
import { paneChoices, suggestPaneName } from '../pane-options.js';
import { store } from '../workspace-store.js';
import { showModal } from './modal.js';

export function createShellDialog(dialog, { transport, addCatalogPane, showNotice, writePaneLayout, paneDialogField, addAutoStartField, submitPaneDialogOnEnter, savePaneDraft, applyUpdatedPane }) {
  function shellDialog(targetWorkspace, recipe, editedPane = null) {
    const other = recipe.other === true;
    dialog.querySelector('.dialog-title').textContent = other ? (editedPane ? 'Configure Other pane' : 'Add Other pane') : (editedPane ? 'Configure terminal pane' : 'Add terminal pane');
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const field = (labelText, node) => paneDialogField(body, labelText, node);
    const name = field(other ? 'Name' : 'Pane name', document.createElement('input'));
    name.required = true;
    name.maxLength = 80;
    name.addEventListener('input', () => {
      name.setCustomValidity(name.value !== editedPane?.title && /\s/.test(name.value)
        ? 'Pane names cannot contain spaces.' : '');
    });
    name.value = editedPane?.title || '';
    const shell = field('Shell', document.createElement('select'));
    shell.required = true;
    if (other) shell.parentElement.hidden = true;
    const shells = other ? [recipe] : paneChoices(store.state).filter(choice => choice.kind === 'shell' && choice.configurable && !choice.other);
    for (const option of shells) shell.add(new Option(option.label, option.id));
    shell.value = recipe.id;
    let nameEdited = Boolean(editedPane);
    const suggestName = () => {
      const label = shell.selectedOptions[0]?.textContent || '';
      name.value = suggestPaneName(store.state.panes, label);
    };
    if (!nameEdited && !other) suggestName();
    name.addEventListener('input', () => { nameEdited = true; });
    shell.addEventListener('change', () => { if (!nameEdited) suggestName(); });
    const cwd = field('Working directory', document.createElement('input'));
    cwd.required = true;
    cwd.value = editedPane?.shellConfig?.cwd || (other ? store.state.currentCwd : store.state.defaultCwd) || '';
    const command = field(other ? 'Startup command (required)' : 'Startup command (optional)', document.createElement('input'));
    command.maxLength = 8192;
    command.required = other;
    command.value = editedPane?.shellConfig?.command || '';
    const autoStart = addAutoStartField(body, editedPane?.shellConfig?.autoStart ?? recipe.autoStart !== false);
    if (other) autoStart.parentElement.hidden = true;
    const adminLabel = document.createElement('label');
    adminLabel.className = 'shell-autostart';
    const elevated = document.createElement('input');
    elevated.type = 'checkbox';
    elevated.checked = editedPane?.shellConfig?.elevated === true;
    adminLabel.append(elevated, document.createTextNode(' Run as administrator '), svgIcon('shield'));
    body.append(adminLabel);
    adminLabel.hidden = other;
    const adminWarning = document.createElement('small');
    adminWarning.className = 'admin-warning';
    adminWarning.textContent = 'Start administrator panes manually. Windows may elevate without asking, depending on UAC settings. Only use this if you trust this TermGrid folder and its controllers.';
    const confirm = dialog.querySelector('[value="confirm"]');
    function updateAdministratorOptions() {
      autoStart.disabled = elevated.checked;
      if (elevated.checked) autoStart.checked = false;
      adminWarning.hidden = other || !elevated.checked;
      confirm.textContent = editedPane ? 'Apply' : autoStart.checked ? 'Create & start' : 'Create';
    }
    elevated.addEventListener('change', updateAdministratorOptions);
    autoStart.addEventListener('change', updateAdministratorOptions);
    updateAdministratorOptions();
    body.append(adminWarning);
    confirm.disabled = !shell.options.length;
    if (editedPane) {
      const hint = document.createElement('small');
      hint.textContent = 'Changes apply when this pane is next started.';
      body.append(hint);
    }
    const form = dialog.querySelector('form');
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm);
    const submit = async event => {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (confirm.disabled || !name.value.trim() || !name.reportValidity() || !cwd.reportValidity() ||
          (other && !command.value.trim()) || !command.reportValidity()) return;
      const options = {
        name: name.value, template: shell.value, cwd: cwd.value, command: command.value,
        autoStart: autoStart.checked, elevated: !other && elevated.checked,
      };
      try {
        await savePaneDraft(form, () => editedPane
          ? writePaneLayout(
              revision => transport.updateLayoutPane(editedPane.id, options, revision),
              updated => applyUpdatedPane(editedPane, updated),
            )
          : addCatalogPane(targetWorkspace, options, options.autoStart));
        if (editedPane) showNotice('Saved to this profile. Changes take effect the next time this pane starts.');
      } catch (error) {
        showNotice(error.message || 'Could not save terminal. Try again. (E_PANE_CREATE)', { kind: 'error' });
      }
    };
    form.addEventListener('submit', submit);
    showModal(dialog, () => {
      form.removeEventListener('submit', submit);
      removeEnterListener();
    }, name);
    name.select();
  }

  return shellDialog;
}
