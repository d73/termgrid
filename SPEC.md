# termgrid: SPEC (draft 1, for review)

A local web app that shows the AI team's consoles (Claude, Agy, Codex 1..8, cmd) as **terminal tiles on a free-form grid**. Tiles drag and resize the way the stocks-dashboard charts do. It replaces ConsoleZ's fixed split tree. Requested by Derek in #consolez.

Follows `web-app-template/TEMPLATE.md`; exceptions are listed at the end.

## 1. Goals and non-goals

Goals
1. Drag a tile by its header to reorder or move it; drag edges and corners to resize; terminal contents refit on resize (cols/rows change, no scaling).
2. Layout and every option persist across refresh and restart (server-side `data/settings.json`).
3. The agentchattr wrappers keep working unchanged in phase 1 (typing into the agent, activity detection).
4. **Closing the window stops termgrid and its agents** (Derek, 2026-11-20). A page reload does not: the server waits 10 s for a client to reconnect before shutting down.
5. No window flashes and no focus steals, at launch or at any time (the PTYs are hidden by construction).

Non-goals (v1)
- Not a general terminal emulator for other users; local only, Derek's machine.
- No tabs-within-tiles, no SSH, no file transfer.
- Not a replacement for the agentchattr chat UI.

## 2. Architecture

```
Browser (PC/laptop)                         termgrid server (Python, 127.0.0.1:8791)
 xterm.js tile  <--WebSocket (binary)-->   /ws/term/<id>  --- ConPTY (pywinpty) --- child process
 grid layout (CSS grid + pointer events)    /api/*  (bootstrap, layout, panes, health)
                                            ring buffer per pane (last 2 MiB) for reattach
```

- **PTY host:** ConPTY through `pywinpty` (portable wheel, no admin). Each pane is a child process started from an argument list, never a shell string. It lives in the **server process**, so a page reload keeps it.
- **Frontend:** `xterm.js` + `fit` addon + `webgl` addon (fallback to canvas), all self-hosted under `/static/vendor/` (CSP `default-src 'self'`). Plain JS modules, no build step.
- **Pane definitions** are data in `data/panes.json`: id, title, command (argument list), cwd, env, role icon. Defaults reproduce today's AI Team: cmd, Claude, Agy, Codex 1, Codex 2; counts as in `start-ai-team.bat --codex-count N`.
- **Wrapper compatibility (phase 1, no agentchattr change):** each pane runs the existing `wrapper.py` as a normal console app inside the ConPTY. The wrapper's `WriteConsoleInput` and screen-buffer reads go to the pseudo console, which is its own console, so they should keep working. **This is the main risk and the first thing to verify** (spike, section 9).
- **Phase 2 (optional, needs an agentchattr PR):** a PTY-native injection and activity path: the host writes the injected text straight to the PTY input and feeds PTY output to `screen_state`, removing the Win32 console scraping. Not required for v1.
- **Reattach (reloads):** on WebSocket connect the server replays the ring buffer, then streams live. Several browser tabs may view one pane; only one at a time may type (the most recent focus wins, others show a read-only badge).
- **Resize:** the frontend measures cols/rows with the fit addon and sends `{resize: cols, rows}`; the server calls the ConPTY resize. Debounced 100 ms.

## 3. Grid behavior (same feel as stocks-dashboard)

- **Workspace tabs** (inside the app; the browser itself shows none): each tab is its own grid. Default: Tab 1 "Team A" = Claude, Agy, Codex 1, Codex 2 (2x2); Tab 2 "Team B" = 4 more agents (2x2). The Launcher pane lives in a narrow strip under the tab bar on every tab. Tabs can be renamed, added, reordered by drag, and removed (a tab with running panes asks first). Moving a tile between tabs: drag it onto a tab header. Each tab has its own saved layout. Terminals in hidden tabs keep running and keep buffering output.
- Default 2x2 layout matches ConsoleZ's approved order (Claude and Agy on top, Codex below).
- **Drag:** the whole header is the handle. The drop target highlights; tiles swap or insert (snap to a 12-column grid, row height 40 px). Dragging past the window edge does **not** close a pane (unlike chart removal: closing a live agent is destructive); closing is an explicit ✕ with a confirm.
- **Resize:** edge and corner handles, minimum tile 20 cols x 6 rows; the grid reflows without overlapping.
- **Keyboard alternative (template MUST):** header focus + `Alt+Arrow` moves a tile, `Alt+Shift+Arrow` resizes it; `F` toggles maximize.
- **Maximize** a tile (icon or double-click header); `Esc` restores. Other tiles keep running.
- **Presets** (icon menu): Team (default), Stack (one column), Focus (one big + strip). A custom layout is saved on every change.
- **Never clobber a drag:** output streaming and refits are paused for the dragged tile until drop.

## 4. UI

Icons over text with instant tooltips and `aria-label`; theme System/Day/Night with `theme-init.js`; template fonts and tokens.

Per-tile header, left to right: role icon + title, status dot (working / idle / needs input from the agentchattr status API when available; otherwise running/exited), then icons: maximize, restart pane, copy output, close. An exited pane shows an inline "Process exited (code N). Restart" (no `alert()`).

Window: Chrome opens the local URL in app mode with a Termgrid-specific profile, without normal browser tabs or address bar. A standalone web manifest makes the site installable; the launcher does not register an installed app. The app's own top bar holds the workspace tabs (with a status dot per tab if any pane there needs input), then layout preset, add pane, theme, settings, health pill.

Mockup (Approved / Not Approved): `mockups/termgrid-mock.png`, posted in #consolez.

## 5. Settings and persistence

`data/settings.json` (versioned, migrations, atomic writes, `.bad` backup): theme, font size, scrollback, layout (per pane x, y, w, h, maximized), preset, idle shutdown minutes. Restored at startup, never reset to defaults. Layout is saved on change, debounced 300 ms.

## 6. Safety (local-only threat model)

A terminal over HTTP is remote code execution if reachable, so this section is stricter than a normal read-only app.
- Bind `127.0.0.1` only; **no LAN mode**. Host allowlist `127.0.0.1`/`localhost`.
- The WebSocket upgrade checks `Host`, requires an `Origin` equal to the host (a page on another site can open a WebSocket to localhost, so this check is mandatory), and requires the per-instance session token. Browsers cannot send custom headers on a WebSocket, so the token is a one-time ticket from `POST /api/ws-ticket` (Origin + token checked), valid 30 s, single use.
- Every write (`/api/*` POST/PUT, resize, input, restart, close) needs the token. Reading terminal output is also gated by the ticket, because output can contain secrets.
- CSP `default-src 'self'`, nosniff, no inline scripts; terminal output is data, never `innerHTML`.
- Pane commands come from `data/panes.json` or server-owned Claude, Agy and Codex templates; the browser cannot supply arbitrary commands. "Add pane" offers unassigned panes and creation of a named agent from those templates. New definitions persist in `data/panes.json`.
- Secrets: agent API keys stay in the wrapper's environment, not in settings. The ring buffer is memory only, never written to disk or logs; the log has pane ids and exit codes only.
- Clipboard: copy and paste use the browser clipboard API on an explicit user action; multi-line paste uses bracketed-paste handling.

## 7. Lifecycle, packaging, errors

- Port **8791** (`TERMGRID_PORT`); confirm it is unique in `localhost-dashboard/services.local.json` before registering.
- `start.bat`/`stop.bat`/`restart.bat` hidden, per template; stop touches only this instance. Stopping the server ends the panes. Closing the window with agents running shows a confirm ("N agents are running. Close and stop them?"); `stop.bat` needs `--force` when panes are running.
- Idle shutdown is replaced by close-stops (above). As a backstop, a server with no client for the 10 s grace period exits regardless of settings.
- Portable: data in `<app>/data/`, `TERMGRID_DATA_DIR` override, PyInstaller `--onedir` bundle, relative paths only.
- Errors carry code + action + full path per template section 10, for example: "Pane Claude could not start. Check the command in C:\...\data\panes.json, then press Restart. (E_PTY_START)".
- `start.bat` is the launch entry point: it starts setup when needed, then starts the server and opens its loopback URL in a standalone Chrome window with a separate profile. `start-termgrid.bat` is a compatibility alias. Presence detects when the last Termgrid page disconnects. ConsoleZ stays available during the transition.
- **Close = stop:** when the last client disconnects and none returns within 10 s, the server ends the panes gracefully (Ctrl+C, then terminate after 5 s) and exits. The stop-on-close behavior is the normal idle path, so it also removes the control file.

## 8. Testing

Unit: layout math (snap, reflow, no overlap), settings migration and `.bad` recovery, ticket single-use and expiry, Host/Origin/token guards, pane-definition validation, ring buffer bounds.
Integration (opt-in, hidden, spare port): start a `cmd /c echo` pane over a real ConPTY, attach by WebSocket, resize, restart, stop.
Browser checks, headless: drag, resize, keyboard move, persistence after reload.
Reported as unverified until tried: real agent CLIs, real wrapper injection, GPU rendering.

## 9. Plan

0. **Spike (about 1 day, blocks everything):** run `wrapper.py claude` inside a pywinpty ConPTY, attach xterm.js, and confirm (a) the TUI renders (Claude, Codex, Agy), (b) the wrapper's injected chat messages reach the agent, (c) activity detection (`screen_state`) still reports working/idle. Exit criterion: all three on a real Claude pane. If (b) or (c) fails, phase 2 (PTY-native path, PR to `d73/agentchattr`) becomes part of v1.
1. Server: pane registry, ConPTY host, WebSocket bridge, ring buffer, guards, tests.
2. Frontend: grid, drag/resize, xterm tiles, keyboard alternative, presets, persistence.
3. Wire-in: `start-termgrid.bat`, status dots from agentchattr, dashboard registration.
4. Docs and cutover: README, error catalog; ConsoleZ kept as a fallback for two weeks.

Branches: `codex/termgrid-*` (Codex builds), `claude/termgrid-*` (second builder and review), Agy leads UX and merges.

## 10. Decisions (Derek, 2026-11-20)

1. App-mode window: no browser bars or tabs. Workspace tabs live inside the app (for example 4 agents on tab 1 and 4 on tab 2).
2. Closing the window stops the agents. No detached pane host.
3. OK to change agentchattr's wrapper to a PTY-native path if the spike fails.

Still open: mockup approval (Approved / Not Approved).

## Exceptions to the template

- The portable application includes its own Python runtime, but the agent panes integrate with a separately running agentchattr checkout and installed agent CLIs. Those services, their own configuration and credentials are outside the bundle; the bundle does not install them. Portable pane defaults store location tokens and resolve them at runtime.

- Idle shutdown is replaced by stop-on-close with a 10 s reconnect grace (Derek's decision), instead of a configurable idle timer.
- No LAN mode at all (stricter than the template).
- A one-time WebSocket ticket in place of a token header (browser limitation).
