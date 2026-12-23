import { paneBadge } from './pane-options.js';

export function el(tag, { className, attrs = {}, text } = {}, ...children) {
  const node = document.createElement(tag);
  if (className !== undefined) node.className = className;
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  node.append(...children);
  return node;
}

const icons = {
  terminal: 'M3 5h18v14H3z M6 9l3 3-3 3 M11 16h5',
  custom: 'M4 5h16v14H4z M7 9l3 3-3 3 M12 16h4',
  maximize: 'M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5',
  reloadWindows: 'M3 4h18v16H3z M3 9h18 M10 9v11',
  power: 'M12 2v10 M7 5a9 9 0 1 0 10 0',
  restart: 'M20 7v5h-5 M19 12a7 7 0 1 1-2-5',
  start: 'M7 4l12 8-12 8z',
  copy: 'M8 8h12v12H8z M4 16V4h12',
  close: 'M5 5l14 14 M19 5L5 19',
  trash: 'M4 7h16 M9 7V4h6v3 M7 7l1 13h8l1-13 M10 10v7 M14 10v7',
  settings: 'M12 3v2 M12 19v2 M3 12h2 M19 12h2 M5.6 5.6L7 7 M17 17l1.4 1.4 M18.4 5.6L17 7 M7 17l-1.4 1.4 M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0z',
  shield: 'M12 3l7 3v5c0 4.5-2.7 7.5-7 10-4.3-2.5-7-5.5-7-10V6z M12 3v18',
  theme: 'M12 3a9 9 0 1 0 9 9H12z M12 3v9h9A9 9 0 0 0 12 3z',
  keyboard: 'M3 6h18v12H3z M6 9h1 M10 9h1 M14 9h1 M18 9h1 M6 12h1 M10 12h1 M14 12h1 M18 12h1 M8 15h8',
  behavior: 'M4 7h16 M4 17h16 M8 4v6 M16 14v6',
  mute: 'M4 9h4l5-4v14l-5-4H4z M17 9l4 6 M21 9l-4 6',
  visual: 'M2 12s4-6 10-6 10 6 10 6-4 6-10 6S2 12 2 12z M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0z',
  bell: 'M5 17h14l-2-3V10a5 5 0 0 0-10 0v4z M10 20h4',
  reset: 'M4 8V4 M4 4h4 M4 4l3 3a7 7 0 1 1-1 9',
  export: 'M12 3v12 M8 11l4 4 4-4 M4 18v3h16v-3',
  import: 'M12 16V4 M8 8l4-4 4 4 M4 18v3h16v-3',
  check: 'M4 12l5 5L20 6',
  edit: 'M4 20l4-1 11-11-3-3L5 16z M14 7l3 3',
  'auto-retile': 'M3 3h8v8H3z M13 3h8v8h-8z M3 13h8v8H3z M13 13h8v8h-8z',
  columns: 'M3 4h4v16H3z M10 4h4v16h-4z M17 4h4v16h-4z',
  rows: 'M4 3h16v4H4z M4 10h16v4H4z M4 17h16v4H4z',
};
export function svgIcon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', icons[name]);
  svg.append(path);
  return svg;
}

export function recipeBadge(recipe) {
  const badge = el('span', { className: 'agent-badge' });
  const { icon, background, fillPath, strokePath, iconFile } = paneBadge(recipe);
  const glyph = svgIcon(Object.hasOwn(icons, recipe.icon) ? recipe.icon : icon || 'custom');
  if (fillPath || strokePath) {
    glyph.replaceChildren();
    for (const [mode, shape] of [['fill', fillPath], ['stroke', strokePath]]) {
      if (!shape) continue;
      const path = document.createElementNS(glyph.namespaceURI, 'path');
      path.setAttribute('d', shape);
      path.classList.add(`badge-${mode}`);
      glyph.append(path);
    }
  }
  if (background) badge.style.background = background;
  badge.dataset.template = recipe.id;
  badge.append(glyph);
  if (iconFile) {
    const image = new Image();
    image.src = `/static/${iconFile}`;
    // Keep the built-in glyph if the asset is missing or cannot be decoded.
    image.decode().then(() => {
      const mask = el('span', { className: 'badge-mask', attrs: { 'aria-hidden': 'true' } });
      mask.style.maskImage = `url("${image.src}")`;
      glyph.replaceWith(mask);
    }, () => {});
  }
  return badge;
}

export function button(label, glyph, action, destructive = false) {
  const item = el('button', {
    className: 'icon-button',
    attrs: { type: 'button', 'aria-label': label, 'data-tooltip': label },
  }, svgIcon(glyph));
  if (destructive) item.dataset.danger = '';
  item.addEventListener('click', event => {
    event.stopPropagation();
    action(item);
  });
  return item;
}
