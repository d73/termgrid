import { el, recipeBadge } from '../dom.js';
import { paneChoiceIndex, paneChoices, suggestPaneName } from '../pane-options.js';
import { store, workspace, paneName } from '../workspace-store.js';
import { showModal, closeModal } from './modal.js';

export function createOpenAddPane(dialog, { addCatalogPane, showNotice, addJobTitleField, submitPaneDialogOnEnter, savePaneDraft, shellDialog }) {
  function paneCard(choice, attrs) {
    return el('button', { className: 'agent-card', attrs: { type: 'button', ...attrs } },
      recipeBadge(choice), choice.label);
  }

  function openAddPane(preselected = null, newWorkspace = null) {
    if (dialog.open || store.paneLayoutPending) return;
    const target = newWorkspace || workspace();
    const choices = paneChoices(store.state);
    const direct = choices.find(choice => choice.id === preselected && choice.kind === 'shell' && choice.configurable);
    if (direct) {
      shellDialog(target, direct);
      return;
    }

    dialog.querySelector('.dialog-title').textContent = 'Add pane';
    dialog.classList.add('add-pane-dialog');
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const workspaceLabel = document.createElement('span');
    workspaceLabel.className = 'agent-workspace';
    workspaceLabel.textContent = target.name;
    const serviceSection = document.createElement('section');
    const serviceHeading = document.createElement('h3');
    serviceHeading.textContent = 'Services';
    const picker = document.createElement('div');
    picker.className = 'agent-picker';
    picker.setAttribute('role', 'radiogroup');
    picker.setAttribute('aria-label', 'Services');
    const shells = choices.filter(choice => choice.kind === 'shell' && choice.configurable);
    const options = choices.filter(choice => !shells.includes(choice));
    let selectedRecipe, jobTitle, edited = false, submitting = false;
    const nameLabel = document.createElement('label');
    nameLabel.textContent = 'Name';
    const name = document.createElement('input');
    name.setAttribute('aria-label', 'Pane name');
    name.required = true;
    name.maxLength = 80;
    name.disabled = true;
    name.placeholder = 'Select a service above...';
    const preview = el('small', { className: 'agent-preview' });
    const error = el('small', { className: 'agent-error', attrs: { role: 'status' } });
    const confirm = dialog.querySelector('[value="confirm"]');
    confirm.textContent = 'Create';
    confirm.disabled = true;
    const existing = new Set(store.state.panes.map(pane => paneName(pane).trim().toLowerCase()));
    function validate() {
      const value = name.value.trim();
      const starts = selectedRecipe.autoStart !== false;
      const description = [selectedRecipe.id, starts ? 'Auto-start' : 'Manual start'];
      if (selectedRecipe.usesPaneName) description.push('Passes pane name');
      if (jobTitle.select.value) description.push(jobTitle.select.value);
      preview.textContent = description.join(' · ');
      confirm.textContent = starts ? 'Create & start' : 'Create';
      // eslint-disable-next-line no-control-regex -- pane names must reject control characters
      const message = !value ? 'Enter a name.' : /[\x00-\x1f]/.test(name.value) ? 'Use a single line for the name.'
        : /\s/.test(name.value) ? 'Pane names cannot contain spaces.'
        : existing.has(value.toLowerCase()) ? 'That name is unavailable.' : '';
      error.textContent = message;
      confirm.disabled = submitting || Boolean(message) || jobTitle.blocked;
    }
    function select(index, focus = false) {
      selectedRecipe = options[index];
      jobTitle.setRecipe(selectedRecipe, jobTitle.select.value);
      name.disabled = false;
      [...picker.children].forEach((card, i) => {
        card.setAttribute('aria-checked', String(i === index));
        card.tabIndex = i === index ? 0 : -1;
      });
      if (!edited) name.value = suggestPaneName(store.state.panes, selectedRecipe.label);
      validate();
      if (focus) picker.children[index].focus();
    }
    options.forEach((choice, index) => {
      const card = paneCard(choice, {
        role: 'radio',
        'aria-checked': 'false',
        tabindex: index === 0 ? 0 : -1,
        'aria-label': choice.label,
        'data-tooltip': 'Create a ' + choice.label + ' pane',
      });
      card.addEventListener('click', () => select(index));
      card.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
        select((index + step + options.length) % options.length, true);
      });
      picker.append(card);
    });
    const shellPicker = el('div', { className: 'shell-picker' });
    let shellChoice;
    for (const choice of shells) {
      const card = paneCard(choice, {
        'aria-label': 'Create ' + choice.label + ' pane',
        'data-tooltip': choice.other ? 'Start a custom command' : 'Start a new ' + choice.label + ' session',
      });
      card.addEventListener('click', () => {
        shellChoice = choice;
        closeModal(dialog, 'shell');
      });
      shellPicker.append(card);
    }
    body.append(workspaceLabel);
    if (options.length) {
      serviceSection.append(serviceHeading, picker);
      body.append(serviceSection);
    }
    if (shells.length) {
      body.append(el('section', { className: 'shell-section' }, el('h3', { text: 'Shells & Custom' }), shellPicker));
    }
    const form = dialog.querySelector('form');
    const removeEnterListener = submitPaneDialogOnEnter(form, confirm, () => jobTitle?.flagInvalid());
    name.addEventListener('input', () => {
      edited = true;
      validate();
    });
    if (options.length) {
      nameLabel.append(name);
      body.append(nameLabel);
      jobTitle = addJobTitleField(body, validate, { showRequirement: true });
      jobTitle.setRecipe(null);
      body.append(preview, error);
      const initial = paneChoiceIndex(options, preselected);
      if (initial !== -1) select(initial);
    } else confirm.hidden = true;
    if (!choices.length) {
      const unavailable = document.createElement('p');
      unavailable.textContent = 'No pane recipes are available in this layout.';
      body.append(unavailable);
    }
    const submit = async event => {
      if (event.submitter?.value !== 'confirm') return;
      event.preventDefault();
      if (!selectedRecipe || submitting || jobTitle.blocked || confirm.disabled) return;
      submitting = true;
      const options = { template: selectedRecipe.id, name: name.value.trim() };
      if (!jobTitle.select.disabled) options.job_title = jobTitle.select.value;
      try {
        await savePaneDraft(form, () => addCatalogPane(target, options, selectedRecipe.autoStart !== false));
      } catch (error) {
        submitting = false;
        if (dialog.open) validate();
        showNotice(error.message || 'Could not add pane. Try again. (E_PANE_CREATE)', { kind: 'error' });
      }
    };
    form.addEventListener('submit', submit);
    showModal(dialog, result => {
      form.removeEventListener('submit', submit);
      removeEnterListener();
      if (result === 'shell') shellDialog(target, shellChoice);
    }, preselected === null ? shellPicker.firstElementChild : null);
  }

  return openAddPane;
}
