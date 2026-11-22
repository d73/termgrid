let autoCopyFailureShown = false;

export function installSelectionCopy(term, element, autoCopyEnabled, notify) {
  let selecting = false;
  let suppressContextMenu = false;
  const copy = (automatic = false) => {
    const text = term.getSelection();
    if (!text) return false;
    const fail = error => {
      let message;
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        message = 'Clipboard unavailable. Open TermGrid over HTTPS or on the host via localhost. (E_CLIPBOARD_UNAVAILABLE)';
      } else if (error?.name === 'NotAllowedError') {
        message = 'Clipboard access denied. Allow clipboard access in your browser and try again. (E_CLIPBOARD_DENIED)';
      } else {
        message = 'Could not copy selection. Try again and check browser clipboard access. (E_CLIPBOARD)';
      }
      if (!automatic || !autoCopyFailureShown) notify(message);
      if (automatic) autoCopyFailureShown = true;
    };
    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') fail();
      else Promise.resolve(navigator.clipboard.writeText(text)).then(() => { autoCopyFailureShown = false; }, fail);
    } catch (error) {
      fail(error);
    }
    return true;
  };
  term.attachCustomKeyEventHandler(event => {
    // Let the browser dispatch its native paste event instead of sending ^V
    // to the terminal. xterm's paste listener handles the clipboard data.
    if (event.type === 'keydown' && event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey && event.key.toLowerCase() === 'v') return false;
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
    if (autoCopyEnabled()) setTimeout(() => copy(true), 0);
  };
}
