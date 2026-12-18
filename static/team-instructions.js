import { button, esc, option, providers } from './team-ui.js';
import { agreements, responsibilities, hierarchy, AGREEMENT_TAB } from './team-model.js';

export function draftSection(state, { dialog, render, request, transport }) {
  const { rows, tab, template, agreement, detected } = state;
  const { manager, node } = hierarchy(state);
  function reportingLine(i) {
    const parent = manager(i);
    if (parent >= -1) return { reportsTo: node(parent)?.name ?? 'You' };
    return { subgroup: node(parent).name, reportsTo: node(manager(parent))?.name ?? 'You' };
  }
  const panel = document.createElement('dialog');
  panel.className = 'writing';
  const section = rows[tab]?.name ?? null;
  const saved = state.editingName && state.directory.teams[state.editingName];
  const current = section === null ? agreement : responsibilities(state, tab);
  const controller = new AbortController();
  panel.innerHTML = `<h2>Draft · ${esc(section ?? 'Team agreement')}</h2>
      <p>Review the prompt before sending. ${saved ? 'It includes the saved agreement and any saved instructions for this section. ' : ''}Unsaved prose stays local.</p>
      <div class="tools hint"><label>Provider <select aria-label="Draft provider">
      ${['codex', 'claude'].map((k) => option(k, providers[k], detected.codex ? 'codex' : 'claude')).join('')}</select></label>
      <small>Uses the selected CLI’s default model and quota.</small></div>
      <textarea aria-label="Guidance" maxlength="4000" placeholder="Optional guidance for this section"></textarea>
      <div class="review"></div><div role="alert"></div>
      <div class="tools">${button('discard', 'Discard', 'quiet')}<div class="grow"></div>${button('review', 'Review prompt', 'primary')}</div>`;
  const get = (selector) => panel.querySelector(selector);
  const provider = get('select'),
    guidance = get('textarea'),
    review = get('.review'),
    next = get('.primary');
  let body, result;
  function reset() {
    review.replaceChildren();
    body = null;
    next.textContent = 'Review prompt';
    get('[role=alert]').textContent = '';
  }
  panel.oninput = (e) => {
    e.stopPropagation();
    reset();
  };
  panel.onclose = () => {
    controller.abort();
    panel.remove();
  };
  panel.onclick = async (e) => {
    e.stopPropagation();
    if (e.target.dataset.do === 'discard') return panel.close();
    if (e.target !== next) return;
    if (result) {
      if (section === null) state.agreement = result;
      else rows[tab].instructions = result;
      state.dirty = true;
      panel.close();
      render();
      return;
    }
    next.disabled = provider.disabled = guidance.disabled = true;
    get('[role=alert]').textContent = '';
    try {
      if (!body) {
        const data = {
          provider: provider.value,
          section,
          template: saved ? '' : agreements[template],
          ...(saved && {
            savedAgreement: saved.agreement ?? '',
            savedInstructions:
              section === null
                ? ''
                : (saved.members[section]?.instructions ??
                  state.generatedSections?.[state.editingName]?.[section] ??
                  ''),
          }),
          guidance: guidance.value,
          roster: rows.map((row, i) => ({
            name: row.name,
            jobTitle: row.title,
            ...reportingLine(i),
          })),
        };
        const approved = await request('/draft-preview', data);
        body = { ...data, approved };
        review.innerHTML = `<h3>Prompt for ${providers[approved.provider]}</h3><pre>${esc(approved.prompt)}</pre>`;
        next.textContent = 'Send to ' + providers[approved.provider];
      } else {
        next.textContent = 'Drafting…';
        const reply = await transport.request('/api/teams/draft', {
          method: 'POST',
          body: JSON.stringify(body),
          signal: controller.signal,
        });
        result = reply.text;
        guidance.hidden = true;
        review.innerHTML = `<div class="comparison"><div><h3>Current</h3><pre>${esc(current)}</pre></div>
            <div><h3>Suggested</h3><pre>${esc(result)}</pre></div></div>`;
        next.textContent = 'Use suggestion';
      }
    } catch (error) {
      reset();
      get('[role=alert]').textContent = error.message;
    } finally {
      next.disabled = false;
      provider.disabled = guidance.disabled = !!result;
    }
  };
  dialog.append(panel);
  panel.showModal();
}

export function instructions(state) {
  const { rows, tab, preview, team, template, agreement } = state;
  const member = rows[tab];
  const file = preview.find((p) => p.name === member?.name);
  return `<div class="row"><div><h2>How should ${esc(team)} work together?</h2><p>Review the shared agreement and each member’s responsibilities.</p></div>
      <select aria-label="Local agreement template" data-field="template">${Object.keys(agreements)
        .map((t) => option(t, t, template))
        .join('')}</select></div>
      <div class="split"><aside>${[AGREEMENT_TAB, ...rows.keys()].map((i) => button('member', i === AGREEMENT_TAB ? 'Team agreement' : rows[i].name, i === tab ? 'on' : '', `data-index="${i}"`)).join('')}</aside>
      <div><div class="row"><h3>${member ? esc(member.name + ' · ' + member.title) : esc(template)}</h3>${button('write', 'Draft with AI')}</div>
      <textarea data-field="instructions" aria-label="Instructions">${esc(member ? responsibilities(state, tab) : agreement)}</textarea>
      ${file ? `<details><summary>Preview ${file.destination}</summary><pre></pre></details>` : '<small>Local editing · AI drafting is optional</small>'}</div></div>`;
}

export function selectTemplate(state, value) {
  if (state.agreement === agreements[state.template] || confirm('Replace the edited shared agreement?')) {
    state.template = value;
    state.agreement = agreements[value];
    state.tab = AGREEMENT_TAB;
  }
}

export function editInstructions(state, value) {
  if (state.tab === AGREEMENT_TAB) state.agreement = value;
  else state.rows[state.tab].instructions = value;
}
