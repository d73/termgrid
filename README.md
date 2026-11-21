# termgrid

Local-only terminal grid, under development. The cmd-pane server core is ready for
integration testing; real agent injection and screen-based activity remain unfinished.
Do not use it as a replacement for ConsoleZ yet. The frontend lives in a separate draft PR.

Install a Windows Python environment with `uv sync --group dev --extra activity`.
Double-click `start-termgrid.vbs` to start the server and the dedicated Edge app
window minimized; open it from the taskbar. `start-termgrid.bat` and `start.bat`
are command-line entry points and can show a console when double-clicked. The
production launch's focus behavior on the normal desktop remains unverified.
The server listens only on `127.0.0.1:8791` (`TERMGRID_PORT` overrides the port).
`stop.bat` refuses to stop running panes; `stop.bat --force` stops them. The control
scripts stop only a server that proves ownership using its per-instance control file.

The data directory defaults to `data/` and may be changed with `TERMGRID_DATA_DIR`.
Pane definitions are local-only in `data/panes.json`; the browser cannot define commands.
For an isolated integration test, create a file with content like:

```json
[{"id":"test","title":"Test","role":"cmd","command":["C:\\Windows\\System32\\cmd.exe","/Q","/K"],"cwd":"C:\\Windows"}]
```

Agent panes can opt into the experimental authenticated PTY bridge with
`"ptyBridge": true` and a command that runs the matching agentchattr wrapper branch.
Bridge secrets are passed to the wrapper in its environment and removed before the
agent CLI starts. With the optional `activity` dependency installed, the server
reconstructs bounded visible screen rows in memory and the wrapper reads them over a
separate authenticated bridge connection. It keeps primary and alternate screens
separately for modes 47, 1047 and 1049. If the model is unavailable, sees an
inconsistent mode transition, or cannot be reconstructed, activity is unknown rather
than idle. The model does not persist screen contents. Real-agent activity classification and portable
packaging remain unverified. On the isolated desktop, Claude completed a queued
prompt and returned a distinct response; 20 of 20 sampled activity screens were
valid. Codex and Agy screen snapshots were valid in the probes, but neither
returned the distinct response, so their end-to-end submission and activity
behavior remain unverified. PTY bridge mode is opt-in per pane; the existing
agentchattr Windows console path remains the default.

The optional screen dependency is unmodified pyte (LGPL-3.0); packaging and other
licenses are described in `THIRD_PARTY.md`. Current client error codes and the
remaining server-catalog gap are in `ERRORS.md`.

Run non-ConPTY unit tests with `python -m unittest discover -s tests`. For the
opt-in Windows ConPTY and launcher suite, run
`.venv\Scripts\python.exe tests\run_isolated.py` from an existing terminal or hidden process. It creates a
never-switched Windows desktop and verifies that the test child is on that desktop
before launching any test panes. The suite uses disposable data under
`C:\Users\DL\Documents\Github\Temp` and a spare loopback port.
The frontend must be present in `static/`; `TERMGRID_STATIC_DIR` can point to a
separate frontend worktree during integration.
