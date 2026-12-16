import { button, recipeBadge } from '../dom.js';
import { paneChoices } from '../pane-options.js';
import { store, workspace } from '../workspace-store.js';
import { showModal, closeModal } from './modal.js';

export function createOpenNewWorkspace(dialog, { openAddPane }) {
  function openNewWorkspace() {
    if (dialog.open) return;
    dialog.querySelector('.dialog-title').textContent = 'New workspace';
    const body = dialog.querySelector('.dialog-body');
    body.replaceChildren();
    body.className = 'dialog-body agent-fields';
    const label = document.createElement('label');
    label.textContent = 'Workspace name';
    const name = document.createElement('input');
    name.setAttribute('aria-label', 'Workspace name');
    name.maxLength = 40;
    name.required = true;
    label.append(name);
    body.append(label);
    const heading = document.createElement('span');
    heading.textContent = 'Choose a pane to start';
    body.append(heading);
    const picker = document.createElement('div');
    picker.className = 'empty-choices';
    const actions = dialog.querySelector('.dialog-actions');
    actions.hidden = true;
    let next = null;
    for (const choice of paneChoices(store.state)) {
      const label = choice.label;
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'agent-card';
      card.dataset.tooltip = `Add ${label}`;
      card.setAttribute('aria-label', `Add ${label}`);
      card.append(recipeBadge(choice), document.createTextNode(label));
      card.addEventListener('click', () => {
        if (!name.value.trim()) {
          name.setCustomValidity('Enter a workspace name.');
          name.reportValidity();
          return;
        }
        const target = { id: crypto.randomUUID(), name: name.value.trim(), layout: {} };
        const preselected = choice.id;
        next = { preselected, target };
        closeModal(dialog);
      });
      picker.append(card);
    }
    name.addEventListener('input', () => name.setCustomValidity(''));
    picker.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
      const cards = [...picker.querySelectorAll('button')];
      const index = cards.indexOf(document.activeElement);
      if (index < 0 || !cards.length) return;
      event.preventDefault();
      const step = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : -1;
      cards[(index + step + cards.length) % cards.length].focus();
    });
    name.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.isComposing) return;
      event.preventDefault();
      if (!name.value.trim()) {
        name.setCustomValidity('Enter a workspace name.');
        name.reportValidity();
        return;
      }
      picker.querySelector('button')?.focus();
    });
    body.append(picker);
    showModal(dialog, result => {
      if (next) openAddPane(next.preselected, next.target);
    }, name);
  }

  return openNewWorkspace;
}
