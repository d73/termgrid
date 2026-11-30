const pasteNotices = {
  unavailable: 'Clipboard access is unavailable here. Press Ctrl+V to paste. (E_CLIPBOARD_UNAVAILABLE)',
  denied: 'Clipboard access is blocked. Allow clipboard access in your browser’s site settings, or press Ctrl+V to paste. (E_CLIPBOARD_DENIED)',
  prompt: 'Allow clipboard access in the browser prompt, or press Ctrl+V to paste. (E_CLIPBOARD_PROMPT)',
  unfocused: 'Focus the TermGrid window and try again, or press Ctrl+V to paste. (E_CLIPBOARD_UNFOCUSED)',
  failed: 'Could not read the clipboard. Try again or press Ctrl+V to paste. (E_CLIPBOARD)',
};

export async function pasteFromClipboard(term, pasteText, notify) {
  // Keep the native keyboard paste target ready even when clipboard access fails.
  term.focus();
  const clipboard = navigator.clipboard;
  if (typeof clipboard?.readText !== 'function') {
    notify(pasteNotices.unavailable);
    return;
  }

  let text;
  try {
    text = await clipboard.readText();
  } catch (error) {
    let reason = 'failed';
    if (error?.name === 'NotAllowedError') {
      if (!document.hasFocus()) {
        reason = 'unfocused';
      } else {
        try {
          const permission = await navigator.permissions?.query({ name: 'clipboard-read' });
          if (permission?.state === 'prompt' || permission?.state === 'denied') reason = permission.state;
        } catch {
          // Some browsers expose the Permissions API without this permission descriptor.
        }
      }
    }
    notify(pasteNotices[reason]);
    return;
  }
  pasteText(text);
}
