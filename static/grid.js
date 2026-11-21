// Pure grid operations; callers persist the returned layout after a user action.
export const COLUMNS = 12;
export const MIN_WIDTH = 3;
export const MIN_HEIGHT = 3;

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
