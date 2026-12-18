// Translate browser gestures into wizard operations.
import { append, editMember, pasteRows, titleOptions } from './team-roster.js';
import { validJobTitle, blank, CUSTOM, PAGE } from './team-model.js';
import { changeManager } from './team-reporting.js';
import { selectTemplate, editInstructions } from './team-instructions.js';

export function addRow(state, { render, find }, row = blank()) {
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
    if (!state.imported && e.key === 'Enter' && e.target.closest('tr') && e.target.tagName === 'INPUT') {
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
      editMember(state.rows[tr.dataset.row], field, value);
      if (field === 'ai') render();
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
  let dragging = null;
  dialog.addEventListener('dragstart', (e) => {
    const item = e.target.closest('[draggable=true]');
    if (!item) return;
    dragging = Number(item.dataset.drop);
    e.dataTransfer.setData('text/plain', String(dragging));
    e.dataTransfer.effectAllowed = 'move';
  });
  dialog.addEventListener('dragover', (e) => {
    const item = e.target.closest('[data-drop]');
    if (dragging === null || !item) return;
    e.preventDefault();
    find('.target')?.classList.remove('target');
    item.classList.add('target');
  });
  dialog.addEventListener('dragend', () => {
    dragging = null;
    find('.target')?.classList.remove('target');
  });
  dialog.addEventListener('drop', (e) => {
    const item = e.target.closest('[data-drop]');
    if (dragging === null || !item) return;
    e.preventDefault();
    const source = dragging;
    dragging = null;
    item.classList.remove('target');
    if (state.page === PAGE.REPORTING) setChart(CUSTOM, source, Number(item.dataset.drop));
    if (state.page === PAGE.LAYOUT) {
      state.swap = source;
      item.click();
    }
  });
}
