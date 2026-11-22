export function installSelectionCopy(term, element, autoCopyEnabled, notify) {
  let selecting = false;
  let suppressContextMenu = false;
  const copy = () => {
    const text = term.getSelection();
    if (!text) return false;
    try {
      Promise.resolve(navigator.clipboard.writeText(text)).catch(() => notify('Could not copy selection. Check clipboard access. (E_CLIPBOARD)'));
    } catch {
      notify('Could not copy selection. Check clipboard access. (E_CLIPBOARD)');
    }
    return true;
  };
  term.attachCustomKeyEventHandler(event => {
    if (event.type === 'keydown' && event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey && event.key.toLowerCase() === 'c' && copy()) {
      event.preventDefault();
      return false;
    }
    return true;
  });
  element.addEventListener('mousedown', event => {
    if (event.button === 0) { selecting = true; document.addEventListener('mouseup', mouseup); }
    if (event.button === 2 && term.hasSelection()) {
      suppressContextMenu = true;
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
  element.addEventListener('contextmenu', event => {
    if (suppressContextMenu || term.hasSelection()) {
      event.preventDefault();
      event.stopImmediatePropagation();
      suppressContextMenu = false;
      copy();
    }
  }, true);
  const mouseup = event => {
    if (event.button !== 0 || !selecting) return;
    selecting = false;
    document.removeEventListener('mouseup', mouseup);
    if (autoCopyEnabled()) setTimeout(copy, 0);
  };
}
