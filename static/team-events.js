import {newSettings} from './team-choices.js';
// Translate browser gestures into wizard operations.
import { append, editMember, pasteRows, titleOptions, updateProvider } from './team-roster.js';
import { validJobTitle, blank, CUSTOM, PAGE } from './team-model.js';
import { changeManager, detachReports, editGroup } from './team-reporting.js';
import { selectTemplate, editInstructions } from './team-instructions.js';

export function addRow(state, { render, find }, row = {...blank(),...newSettings(state)}) {
  append(state, row);
  render();
  find(`[data-row="${state.rows.length - 1}"] input:not(:disabled)`)?.focus();
}

export function readPosition(dialog) {
  return Object.fromEntries(
    [...dialog.querySelectorAll('[data-place]')].map((el) => [
      el.dataset.place,
      el.type === 'number' ? el.valueAsNumber : el.value.trim(),
    ]),
  );
}

function selection(dialog) {
  return [...dialog.querySelectorAll('[data-group-member]:checked')].map((el) => Number(el.value));
}

export function createGroup(state, { dialog, render, problem }, target) {
  const selected = selection(dialog);
  const name = prompt('Group name');
  if (name === null) return;
  try {
    editGroup(state, 'createGroup', undefined, selected, name.trim(), target);
    render();
  } catch (error) {
    problem(error.message);
  }
}

export function bindEvents(state, ui) {
  const { dialog, render, find, problem } = ui;
  // Commit on field change, never on each keystroke. Keep focus on the next row.
  let pending = Promise.resolve();
  function remember(values) {
    state.jobTitles ??= [];
    const titles = [...new Set(values.map(value => value.trim()))]
      .filter(title => validJobTitle(title) && !state.jobTitles.includes(title));
    if (!titles.length) return;
    state.jobTitles.push(...titles);
    find('#team-titles').innerHTML = titleOptions(state);
    pending = pending.then(() => ui.request('/job-titles', { titles })).catch(error => {
      state.jobTitles = state.jobTitles.filter(title => !titles.includes(title));
      if (dialog.open) problem('Could not remember job titles. ' + error.message);
    });
  }
  dialog.addEventListener('change', e => {
    if (e.target.hasAttribute('data-group-member')) {
      const count = dialog.querySelectorAll('[data-group-member]:checked').length;
      const create = find('[data-do="createGroup"]');
      create.disabled = count < 2;
      create.textContent = 'Group selected (' + count + ')';
    }
    if (e.target.dataset.field === 'title') remember([e.target.value]);
  });
  function setChart(...args) {
    try {
      changeManager(state, ...args);
      render();
    } catch (error) {
      problem(error.message);
    }
  }
  dialog.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (state.page === PAGE.REPORTING && state.leader === CUSTOM &&
        !e.ctrlKey && !e.metaKey && !e.altKey && !e.repeat && !e.isComposing &&
        !e.target.closest('select,textarea,[contenteditable],input:not([type=checkbox])')) {
      if (e.key.toLowerCase() === 'g' && selection(dialog).length >= 2) {
        e.preventDefault();
        createGroup(state, ui);
      } else if (['Delete', 'Backspace'].includes(e.key) && e.target.matches('.group-header')) {
        e.preventDefault();
        e.target.querySelector('[data-do="ungroup"]').click();
      }
    }
    if (e.target.matches('.edit-roster select') && e.key === 'Enter' && e.target.showPicker) {
      e.preventDefault();
      e.target.showPicker();
      return;
    }
    if (!state.editingName && !state.imported && e.key === 'Enter' && e.target.closest('tr') && e.target.tagName === 'INPUT') {
      e.preventDefault();
      if (e.target.dataset.field === 'title') remember([e.target.value]);
      addRow(state, ui);
    }
  });
  dialog.addEventListener('paste', (e) => {
    if (state.imported || e.target.dataset.field !== 'name' || e.target.disabled) return;
    const text = e.clipboardData.getData('text/plain').replace(/\r/g, '').replace(/\n+$/, '');
    if (!/[\n\t]/.test(text)) return;
    e.preventDefault();
    const index = Number(e.target.closest('tr').dataset.row);
    try {
      const titles = pasteRows(state, index, text);
      remember(titles);
      render();
      find(`[data-row="${index}"] [data-field="title"]`).focus();
    } catch (error) {
      problem(error.message);
    }
  });
  dialog.addEventListener('input', (e) => {
    const { field } = e.target.dataset;
    if (!field) return;
    const value = e.target.value;
    state.dirty = true;
    const tr = e.target.closest('tr');
    if (tr) {
      editMember(state.rows[tr.dataset.row], field, value, state);
      if (field === 'ai') updateProvider(state, tr);
      return;
    }
    switch (field) {
      case 'team':
        state.team = value;
        break;
      case 'leader':
        setChart(Number(value));
        break;
      case 'parent':
        setChart(CUSTOM, Number(e.target.dataset.index), Number(value));
        break;
      case 'template':
        selectTemplate(state, value);
        render();
        break;
      case 'instructions':
        editInstructions(state, value);
        find('details')?.removeAttribute('open');
        break;
    }
  });
  dialog.addEventListener('click', (e) => {
    if (!e.target.closest('button,select,label')) e.target.closest('.group-header')?.focus();
  });

  let drag = null;
  dialog.addEventListener('dragstart', (e) => {
    const item = e.target.closest('[draggable=true]');
    if (!item) return;
    const source = Number(item.dataset.drop);
    const selected = selection(dialog);
    const batch = selected.length > 1 && selected.includes(source);
    drag = { source, item, batch, x: e.clientX, y: e.clientY };
    e.dataTransfer.setData('text/plain', String(source));
    e.dataTransfer.effectAllowed = 'move';
    if (batch) {
      const label = document.createElement('div');
      label.className = 'drag-label';
      label.textContent = selected.map((i) => state.rows[i].name).join(' · ');
      find('.tree').append(label);
      e.dataTransfer.setDragImage(label, 12, 12);
      requestAnimationFrame(() => label.remove());
    }
  });

  function sideways(e) {
    const dx = Math.abs(e.clientX - drag.x);
    return state.page === PAGE.REPORTING && !drag.batch &&
      dx >= 140 && dx > 2 * Math.abs(e.clientY - drag.y);
  }

  function clearDrag() {
    drag?.item.classList.remove('detaching');
    find('.target')?.classList.remove('target');
    drag = null;
  }

  dialog.addEventListener('dragover', (e) => {
    if (!drag) return;
    const item = e.target.closest('[data-drop]');
    const detach = sideways(e);
    find('.target')?.classList.remove('target');
    drag.item.classList.toggle('detaching', detach);
    if (!item && !detach && !drag.batch) return;
    e.preventDefault();
    if (!detach) item?.classList.add('target');
  });
  dialog.addEventListener('dragend', clearDrag);
  dialog.addEventListener('drop', (e) => {
    if (!drag) return;
    e.preventDefault();
    const item = e.target.closest('[data-drop]');
    const { source, batch } = drag;
    const detach = sideways(e);
    clearDrag();
    if (state.page === PAGE.REPORTING) {
      const target = item ? Number(item.dataset.drop) : undefined;
      if (batch) {
        createGroup(state, ui, selection(dialog).includes(target) ? undefined : target);
      } else if (detach) {
        detachReports(state, source);
        render();
      } else if (item) setChart(CUSTOM, source, target);
    }
    if (state.page === PAGE.LAYOUT && item) {
      state.swap = source;
      item.click();
    }
  });
}
