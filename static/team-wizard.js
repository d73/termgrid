import {newSettings} from './team-choices.js';
import {
  AGREEMENT_TAB,
  FLAT,
  PAGE,
  candidate,
  clearHistory,
  draftData,
  draftKey,
  hierarchy,
  initialState,
  openSavedTeam,
  resumeDraft,
} from './team-model.js';

export class DraftStore {
  constructor(storage = () => window.localStorage) {
    this.storage = storage;
  }

  read() {
    try {
      const draft = JSON.parse(this.storage().getItem(draftKey));
      return Array.isArray(draft?.rows) && Array.isArray(draft.seats) ? draft : null;
    } catch {
      return null;
    }
  }

  write(state) {
    this.storage().setItem(draftKey, JSON.stringify(draftData(state)));
  }

  discardIfUnchanged(draft) {
    try {
      if (!draft || JSON.stringify(this.read()) !== JSON.stringify(draft)) return false;
      this.storage().removeItem(draftKey);
      return true;
    } catch {
      // Saving the team succeeded even if browser storage is unavailable.
    }
  }
}

// The wizard coordinates transitions. Screen modules edit only their part of the draft.
export class TeamWizard {
  #post;
  #drafts;

  constructor(snapshot, detected, build, post, drafts = new DraftStore()) {
    this.#post = post;
    this.#drafts = drafts;
    this.state = initialState(snapshot, detected, drafts.read(), build);
    if (detected.catalog) Object.assign(this.state.rows[0],newSettings(this.state));
  }

  checkpoint(storage) {
    if (!this.state.dirty) return false;
    storage.setItem(draftKey, JSON.stringify(draftData(this.state)));
    return true;
  }

  restoreCheckpoint(storage) {
    const saved = new DraftStore(() => storage).read();
    if (!saved) return false;
    // Keep the shared draft independent. A restored edit must still pass revision checks.
    const restored = { ...this.state, draft: saved };
    resumeDraft(restored);
    Object.assign(this.state, draftData(restored), { setup: restored.setup, dirty: true, resumed: false });
    this.start();
    storage.removeItem(draftKey);
    return true;
  }

  get editing() {
    return this.state.page >= PAGE.MEMBERS && this.state.page <= PAGE.LAYOUT;
  }

  #show(page) {
    Object.assign(this.state, { page, tab: AGREEMENT_TAB, swap: null });
  }

  start() {
    this.#show(PAGE.MEMBERS);
  }

  edit(index) {
    openSavedTeam(this.state, this.state.saved[index]);
    this.start();
  }

  importLayout({ team, rows, imported, receipt }) {
    Object.assign(this.state, {
      team,
      rows,
      imported,
      receipt,
      seats: [...rows.keys()],
      leader: FLAT,
      groups: [],
      editingName: null,
      preview: [],
      manual: true,
      dirty: true,
    });
    clearHistory(this.state);
    this.start();
  }

  resume() {
    resumeDraft(this.state);
    this.start();
    return this.state.draft.revision !== this.state.revision;
  }

  deleteDraft() {
    if (!this.#drafts.discardIfUnchanged(this.state.draft))
      throw new Error('Could not delete the draft. Reopen Team Builder to check the latest draft.');
    this.state.draft = null;
  }

  saveDraft(approveOverwrite) {
    const current = this.#drafts.read();
    if (
      current &&
      (!this.state.resumed || JSON.stringify(current) !== JSON.stringify(this.state.draft)) &&
      !approveOverwrite()
    )
      return false;
    this.#drafts.write(this.state);
    this.state.dirty = false;
    return true;
  }

  selectSection(index) {
    if (index === AGREEMENT_TAB || this.state.rows[index]) this.state.tab = index;
  }

  async refreshPreview() {
    const result = await this.#post('/preview', candidate(this.state));
    this.state.preview = result.members;
  }

  async goTo(page) {
    const state = this.state;
    if (
      !this.editing ||
      !Number.isInteger(page) ||
      page < PAGE.MEMBERS ||
      page > PAGE.LAYOUT ||
      (!state.editingName && page > state.page + 1)
    )
      throw new Error('Choose an available setup step.');
    if (page > state.page) {
      // Stage automatic seating on a copy. A rejected preview leaves the draft unchanged.
      const seats = state.seats.length ? state.seats : hierarchy(state).ordered();
      const result = await this.#post('/preview', candidate({ ...state, seats }));
      Object.assign(state, { seats, preview: result.members });
    }
    this.#show(page);
  }

  async advance(approveEdit) {
    const state = this.state;
    if (state.page !== PAGE.LAYOUT) return this.goTo(state.page + 1);
    const payload = candidate(state);
    if (state.editingName) {
      const summary = await this.#post('/edit', payload);
      if ((summary.newName || summary.affectedTeams.length) && !approveEdit(state.team, summary)) return;
      payload.confirm = summary;
    }
    const result = await this.#post(state.editingName ? '/edit' : '/create', payload);
    state.path = result.path;
    state.revision = result.revision;
    state.dirty = false;
    if (state.resumed) this.#drafts.discardIfUnchanged(state.draft);
    this.#show(PAGE.COMPLETE);
  }
}
