// Pure grid operations; callers persist the returned layout after a user action.
export const COLUMNS = 12;
export const MIN_WIDTH = 3;
export const MIN_HEIGHT = 3;

// Fill the viewport in reading order; beyond 16 panes use scrollable rows.
export function autoRetile(layout) {
  const ids = Object.keys(layout).sort((a, b) => layout[a].y - layout[b].y || layout[a].x - layout[b].x);
  if (!ids.length) return {};
  const cols = ids.length <= 3 ? ids.length : ids.length === 4 ? 2 : ids.length <= 6 ? 3 : 4;
  const rows = Math.ceil(ids.length / cols), result = {};
  let index = 0;
  for (let row = 0; row < rows; row++) {
    const count = Math.min(cols, ids.length - index);
    const y = ids.length > 16 ? row * 3 : Math.floor(row * 12 / rows);
    const h = ids.length > 16 ? 3 : Math.floor((row + 1) * 12 / rows) - y;
    for (let col = 0; col < count; col++) {
      const rowCols = ids.length > 16 ? 4 : count;
      const x = Math.floor(col * 12 / rowCols);
      result[ids[index++]] = { x, y, w: Math.floor((col + 1) * 12 / rowCols) - x, h };
    }
  }
  return result;
}

// Append new members after the existing reading order before filling the grid.
export function addRetiled(layout, id) {
  if (layout[id]) return layout;
  const bottom = Math.max(0, ...Object.values(layout).map(rect => rect.y + rect.h));
  return autoRetile({ ...layout, [id]: { x: 0, y: bottom, w: 3, h: 3 } });
}

export function removeRetiled(layout, id) {
  if (!layout[id]) return layout;
  const remaining = { ...layout };
  delete remaining[id];
  return autoRetile(remaining);
}

export function intersects(a, b) {
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
}

export function clampRect(rect) {
  const w = Math.max(MIN_WIDTH, Math.min(COLUMNS, Math.round(rect.w)));
  return {
    x: Math.max(0, Math.min(COLUMNS - w, Math.round(rect.x))),
    y: Math.max(0, Math.round(rect.y)),
    w,
    h: Math.max(MIN_HEIGHT, Math.round(rect.h)),
  };
}

// Swapping complete slots preserves sizes and cannot introduce overlaps.
export function swap(layout, first, second) {
  if (!layout[first] || !layout[second] || first === second) return layout;
  return { ...layout, [first]: { ...layout[second] }, [second]: { ...layout[first] } };
}

export function clampViewport(rect) {
  const h = Math.max(MIN_HEIGHT, Math.min(12, Math.round(rect.h)));
  const result = clampRect({ ...rect, h });
  return { ...result, y: Math.min(12 - h, result.y) };
}

// Existing scrollable layouts remain valid, but a new move cannot create overflow.
export function fitsDrop(before, after) {
  return Object.entries(after).every(([id, rect]) => {
    const old = before[id];
    const unchanged = old && ['x', 'y', 'w', 'h'].every(key => old[key] === rect[key]);
    return unchanged || (rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= 12 && rect.y + rect.h <= 12);
  });
}

// Split the opposite half into cells at least 3x3. Return null when it cannot fit.
export function snapEdge(layout, id, edge) {
  if (!layout[id] || !['left', 'right', 'top', 'bottom'].includes(edge)) return null;
  const others = Object.keys(layout).filter(key => key !== id)
    .sort((a, b) => layout[a].y - layout[b].y || layout[a].x - layout[b].x);
  if (others.length > 8) return null;
  const vertical = edge === 'left' || edge === 'right';
  const result = { [id]: vertical
    ? { x: edge === 'left' ? 0 : 6, y: 0, w: 6, h: 12 }
    : { x: 0, y: edge === 'top' ? 0 : 6, w: 12, h: 6 } };
  if (!others.length) return result;
  const cols = Math.min(vertical ? 2 : 4, others.length);
  const rows = Math.ceil(others.length / cols);
  const areaW = vertical ? 6 : 12, areaH = vertical ? 12 : 6;
  const x0 = edge === 'left' ? 6 : 0, y0 = edge === 'top' ? 6 : 0;
  others.forEach((key, index) => {
    const col = index % cols, row = Math.floor(index / cols);
    const x = Math.floor(col * areaW / cols), y = Math.floor(row * areaH / rows);
    result[key] = { x: x0 + x, y: y0 + y,
      w: Math.floor((col + 1) * areaW / cols) - x,
      h: Math.floor((row + 1) * areaH / rows) - y };
  });
  return result;
}

// Move colliding tiles down, preserving their horizontal positions and sizes.
export function place(layout, id, proposed) {
  const moved = clampRect(proposed);
  const result = { ...layout, [id]: moved };
  const settled = [moved];
  const remaining = Object.entries(layout).filter(([key]) => key !== id)
    .sort((a, b) => a[1].y - b[1].y || a[1].x - b[1].x);
  for (const [key, value] of remaining) {
    const tile = clampRect(value);
    let collision = settled.find(other => intersects(tile, other));
    while (collision) {
      tile.y = collision.y + collision.h;
      collision = settled.find(other => intersects(tile, other));
    }
    result[key] = tile;
    settled.push(tile);
  }
  return result;
}

export function preset(ids, kind) {
  const result = {};
  ids.forEach((id, index) => {
    if (kind === 'stack') result[id] = { x: 0, y: index * 8, w: 12, h: 8 };
    else if (kind === 'focus') result[id] = index === 0
      ? { x: 0, y: 0, w: 9, h: 16 }
      : { x: 9, y: (index - 1) * 5, w: 3, h: 5 };
    else result[id] = { x: (index % 2) * 6, y: Math.floor(index / 2) * 6, w: 6, h: 6 };
  });
  return result;
}
