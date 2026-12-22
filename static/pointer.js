import { el } from './dom.js';
import { place, swap, snapEdge, clampViewport, fitsDrop } from './grid.js';
import { store, workspace, layoutStyle, paneName, addPaneToWorkspace, removePaneFromWorkspace } from './workspace-store.js';

export function createPointerInteractions(grid, {
  changeRect, flush, render, renderPositions, scheduleFit, scheduleSave, showNotice, afterPaneMove,
}) {
  function pixels(value) {
    const first = value.split(/\s+/, 1)[0];
    return first.endsWith('px') ? Number(first.slice(0, -2)) : NaN;
  }

  function measureGrid() {
    const bounds = grid.getBoundingClientRect();
    if (bounds.width <= 0 || bounds.height <= 0) return null;
    const style = getComputedStyle(grid);
    const paddingLeft = pixels(style.paddingLeft);
    const paddingTop = pixels(style.paddingTop);
    if (!(grid.clientWidth > paddingLeft + pixels(style.paddingRight)) ||
        !(grid.clientHeight > paddingTop + pixels(style.paddingBottom))) return null;
    // The template properties report the used track sizes, including implicit rows.
    // gridAutoRows can still contain the unresolved max(...) expression.
    const column = pixels(style.gridTemplateColumns);
    const row = pixels(style.gridTemplateRows);
    const stepX = column + pixels(style.columnGap);
    const stepY = row + pixels(style.rowGap);
    if (![column, row, stepX, stepY].every(length => Number.isFinite(length) && length > 0)) return null;
    return {
      bounds, stepX, stepY,
      left: bounds.left + grid.clientLeft + paddingLeft - grid.scrollLeft,
      top: bounds.top + grid.clientTop + paddingTop - grid.scrollTop,
    };
  }

  function integerRect(rect) {
    return rect && [rect.x, rect.y, rect.w, rect.h].every(Number.isInteger);
  }

  function pointerResize(event, id, direction) {
    const space = workspace();
    if (layoutStyle(space) !== 'auto-retile') return;
    event.preventDefault();
    event.stopPropagation();
    const origin = workspace().layout[id];
    const startX = event.clientX;
    const startY = event.clientY;
    if (!integerRect(origin) || ![startX, startY].every(Number.isFinite) || !measureGrid()) return;
    store.dragging = id;
    const move = moveEvent => {
      if (workspace() !== space || layoutStyle(space) !== 'auto-retile') return;
      const geometry = measureGrid();
      if (!geometry || ![moveEvent.clientX, moveEvent.clientY].every(Number.isFinite)) return;
      const dx = Math.round((moveEvent.clientX - startX) / geometry.stepX);
      const dy = Math.round((moveEvent.clientY - startY) / geometry.stepY);
      const next = { ...origin };
      if (direction.includes('e')) next.w += dx;
      if (direction.includes('s')) next.h += dy;
      if (direction.includes('w')) {
        next.x += dx;
        next.w -= dx;
      }
      if (direction.includes('n')) {
        next.y += dy;
        next.h -= dy;
      }
      if (integerRect(next)) changeRect(id, next);
    };
    const done = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', done);
      window.removeEventListener('pointercancel', done);
      window.removeEventListener('blur', done);
      store.dragging = null;
      flush(id);
      scheduleFit();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', done);
    window.addEventListener('pointercancel', done);
    window.addEventListener('blur', done);
  }

  function pointerDrag(event, pane, tile, head) {
    if (event.button !== 0 || event.target.closest('button')) return;
    event.preventDefault();
    head.focus({ preventScroll: true });
    const startX = event.clientX, startY = event.clientY;
    const source = workspace(), style = layoutStyle(source);
    const fixed = style !== 'auto-retile';
    const stillCurrent = () => workspace() === source && layoutStyle(source) === style;
    if (![startX, startY].every(Number.isFinite)) return;
    const rect = tile.getBoundingClientRect();
    const offsetX = startX - rect.left, offsetY = startY - rect.top;
    let active = false, target = null, preview, pill;
    const clearTarget = () => {
      document.querySelectorAll('.drop-target, .swap-target').forEach(el => el.classList.remove('drop-target', 'swap-target'));
      preview?.remove();
      preview = null;
    };
    const move = e => {
      if (!active && Math.hypot(e.clientX - startX, e.clientY - startY) < 5) return;
      clearTarget();
      target = null;
      if (!stillCurrent() || ![e.clientX, e.clientY].every(Number.isFinite)) return;
      const geometry = fixed ? null : measureGrid();
      if (!fixed && !geometry) return;
      if (!active) {
        active = true;
        store.dragging = pane.id;
        tile.classList.add('origin-placeholder');
        pill = el('div', { className: 'drag-pill' }, head.firstElementChild.cloneNode(true), paneName(pane));
        document.body.append(pill);
      }
      pill.style.left = `${e.clientX + 12}px`;
      pill.style.top = `${e.clientY + 12}px`;
      const under = document.elementFromPoint(e.clientX, e.clientY);
      const tab = under?.closest('.tab[data-workspace-index]');
      if (tab && !tab.dataset.web && Number(tab.dataset.workspaceIndex) !== store.selected) {
        tab.classList.add('drop-target');
        target = { type: 'tab', index: Number(tab.dataset.workspaceIndex) };
        return;
      }
      const other = under?.closest('.tile');
      const swapTarget = other && other !== tile && source.layout[other.dataset.pane];
      if (fixed) {
        if (swapTarget) {
          other.classList.add('swap-target');
          target = { type: 'swap', id: other.dataset.pane };
        }
        return;
      }
      const { bounds, left, top, stepX, stepY } = geometry;
      if (e.clientX < bounds.left || e.clientX > bounds.right || e.clientY < bounds.top || e.clientY > bounds.bottom) return;
      const distances = [['left', e.clientX - bounds.left], ['right', bounds.right - e.clientX],
        ['top', e.clientY - bounds.top], ['bottom', bounds.bottom - e.clientY]].sort((a, b) => a[1] - b[1]);
      if (distances[0][1] <= 36) {
        const edge = distances[0][0];
        target = { type: 'edge', edge };
        preview = document.createElement('div');
        preview.className = `edge-preview edge-${edge}`;
        preview.setAttribute('aria-hidden', 'true');
        preview.textContent = '⊞';
        grid.append(preview);
        return;
      }
      if (swapTarget) {
        other.classList.add('swap-target');
        target = { type: 'swap', id: other.dataset.pane };
        return;
      }
      const next = { ...workspace().layout[pane.id],
        x: Math.round((e.clientX - offsetX - left) / stepX),
        y: Math.round((e.clientY - offsetY - top) / stepY) };
      if (!integerRect(next)) return;
      const proposed = clampViewport(next);
      target = { type: 'open', rect: proposed };
      preview = el('div', { className: 'grid-preview', attrs: { 'aria-hidden': 'true' } });
      preview.style.gridColumn = `${proposed.x + 1} / span ${proposed.w}`;
      preview.style.gridRow = `${proposed.y + 1} / span ${proposed.h}`;
      grid.append(preview);
    };
    const finish = e => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', finish);
      window.removeEventListener('pointercancel', cancel);
      window.removeEventListener('blur', cancel);
      if (!active) return;
      clearTarget();
      pill.remove();
      tile.classList.remove('origin-placeholder');
      if (e.type === 'pointerup' && target && stillCurrent() && (fixed || measureGrid())) {
        if (target.type === 'tab') {
          const space = store.state.settings.workspaces[target.index];
          removePaneFromWorkspace(workspace(), pane.id);
          addPaneToWorkspace(space, pane.id);
          if (afterPaneMove()) return;
          scheduleSave();
          render();
        } else {
          let result;
          if (target.type === 'swap') result = swap(workspace().layout, pane.id, target.id);
          else if (target.type === 'edge') result = snapEdge(workspace().layout, pane.id, target.edge);
          else result = place(workspace().layout, pane.id, target.rect);
          if (result && (target.type === 'swap' || fitsDrop(workspace().layout, result))) {
            workspace().layout = result;
            renderPositions();
            scheduleSave();
          } else showNotice('The tiles cannot fit in the workspace at that position.');
        }
      }
      store.dragging = null;
      flush(pane.id);
      scheduleFit();
    };
    const cancel = e => finish(e);
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', finish);
    window.addEventListener('pointercancel', cancel);
    window.addEventListener('blur', cancel);
  }

  return { pointerDrag, pointerResize };
}
