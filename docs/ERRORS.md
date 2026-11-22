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
| `E_CLIPBOARD` | Output could not be copied. Check browser clipboard access and retry. |
