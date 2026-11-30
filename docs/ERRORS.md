# Error codes

The frontend currently emits these codes. The server's structured error catalog is not complete: some API errors still return FastAPI `detail` only and the frontend shows `E_REQUEST`. Do not treat this list as proof that every server error meets the template yet.

| Code | Meaning and next step |
| --- | --- |
| `E_BOOTSTRAP` | The workspace could not load. Reload; if it still fails, restart termgrid. |
| `E_SESSION` | The server did not provide a session token. Restart termgrid. |
| `E_SETTINGS_SAVE` | A settings change could not be saved. Retry the change. |
| `E_REQUEST` | A server request failed. Follow the returned detail and retry. |
| `E_CONNECTION` | The presence or heartbeat connection failed repeatedly. Restart the app and reload. |
| `E_TERMINAL_CONNECTION` | A pane connection failed repeatedly. Restart termgrid and reload. |
| `E_TERMINAL_FRAME` | The server sent a terminal message the client could not decode. Restart termgrid. |
| `E_PANE_ACTION` | An invalid pane action was requested. Reload and use the pane controls. |
| `E_ACTION` | An action failed without a specific message. Retry the action. |
| `E_CLIPBOARD` | The browser could not copy or read the clipboard. Try again. For paste, use Ctrl+V. |
| `E_CLIPBOARD_UNAVAILABLE` | The browser does not expose the required clipboard operation. Use HTTPS or localhost for clipboard API access. For paste, use Ctrl+V. |
| `E_CLIPBOARD_DENIED` | The browser blocked clipboard access. Allow clipboard access in the site's browser permissions. For paste, use Ctrl+V. |
| `E_CLIPBOARD_PROMPT` | Clipboard read permission is still pending. Allow access in the browser prompt or press Ctrl+V. |
| `E_CLIPBOARD_UNFOCUSED` | The document was unfocused when the browser rejected the clipboard read. Focus TermGrid and try again or press Ctrl+V. |
