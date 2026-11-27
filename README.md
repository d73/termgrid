# termgrid

Local-only terminal grid, under development. Real agent injection and screen-based
activity remain under test. Do not use it as a replacement for ConsoleZ yet.

Close the ConsoleZ team first to avoid starting duplicate sessions. Run `start.bat` for the generic instance defined by `generic.json`, or `start.bat --config ai.json` for the existing AI team. No-argument stop and restart use `generic.json` too. Its initial layout is applied only for a fresh generic profile; later workspace and pane edits are preserved.
`ai.json` lists consoles, AI agents and workspace membership. Each AI server start reapplies the configured panes and layouts and retains saved agent pane overrides. Other tabs and their panes are preserved. Unrelated panes in a configured tab move to a preserved tab. If the file is invalid or conflicts with saved identities, the server logs the error and uses the saved state. Relative data paths resolve from the JSON file. For this AI configuration, its port and data directory take precedence over environment overrides.

Use **Configure pane** in an agent pane’s header to edit its display name, working directory and auto-start setting. Saving keeps the current session and chat identity. The working directory applies the next time the pane starts. Wrapped agents require an AgentChattr version with the wrapper’s `--working-directory` option.

`default-configs.json` contains the default port and data folder for each profile, shared settings, shell commands, and installed-agent defaults. `generic.json` and `ai.json` specify each instance's panes and workspaces and can override its port and data folder. The application folder is `${APP}`. Relative data paths resolve from the instance file.

In `pane_templates` and individual `panes`, `executable` names the program; alternatively, `command` accepts an executable and argument array (or quoted command string). `args` accepts an array or a Windows-quoted string. Arguments are parsed without a shell before `${id}` and `${title}` substitution; a title with spaces stays one argument. `${id}` is the pane ID and `${title}` is its display name, defaulting to the ID. For example, `--label "${title}" --name "${id}"` for c1 becomes four arguments: `--label`, `c1`, `--name`, `c1`. Use `installed_agent` to select a shared installed-agent executable and default args, or specify `command` and `args` explicitly. Templates can run programs directly without AgentChattr; `ptyBridge` defaults to false for general panes; set it to true to enable the bridge. Bridge integration requires the program to support TermGrid's bridge protocol. The provided AI templates launch AgentChattr's wrapper, which separately chooses its own underlying agent executable; changing the shared installed-agent path affects direct launches, not that wrapper.

Each workspace `panes` list names its panes in reading order, for example `["c1", "c2", "c3", "c4"]`. Startup automatically tiles them using the same rules as the browser; four panes form a 2×2 grid. Duplicate or unknown pane IDs and circular or unknown templates are rejected. Existing files can still use `grid` rows or explicit `layout` coordinates for custom layouts. A workspace must use only one of these forms.
`${WORKSPACE}`, `${COMSPEC}`, `${USERPROFILE}`, and `${LOCALAPPDATA}` resolve from the current environment. Runtime settings, logs, browser profiles and control files remain under the data directory.
Each sets up TermGrid if needed, starts its own server and opens a standalone Chrome app
window with its own profile under `data/browser-profile`. The launcher finds Chrome in
Windows' registered app paths; set `TERMGRID_BROWSER_PATH` to override it.
`start.bat` can show a console when launched. The service
dashboard should use `start.bat --config ai.json`, `stop.bat --config ai.json`, and `restart.bat --config ai.json` for the AI instance. `scripts/setup/start-termgrid.vbs` is the
windowless helper used by `start.bat`. Setup runs in the background and may take a few
minutes; the dashboard's normal start timeout may expire before first-time setup completes.
The app
launcher requests a visible, focused, maximized window; Windows and Chrome decide activation, and focus has not been verified in a real launch. The web manifest also makes the
site installable, but the launcher does not register it as an installed Windows app.
Closing the last Termgrid window ends the server and its
panes after the presence grace period. If the browser discards the last Termgrid
tab and closes its connection, the server and panes can stop the same way.

For a dedicated AI instance, set `"keep_running_without_browser": true` in its
instance configuration to keep the backend and panes running without a window.
From the checkout, `python -m backend.control start --config <config>` starts
the configured instance without opening Chrome. Use the same config with
`python -m backend.control stop --config <config> --force` when you want to stop
the instance and its running panes.
Both servers listen only on loopback. The AI instance uses the port and data directory in `ai.json` (initially 8791 and `data/`); the generic instance defaults to port 8792 and `data/generic/`, configured in `generic.json`. A port occupied by another service is never stopped.
On first launch, the helper searches PATH for Python, falling back to the sibling `agentchattr` Python environment, to
create its own `.venv` and download pinned dependencies from PyPI over the network.
The bootstrap Python must be version 3.12 or newer. Setup notifications do not request
window focus. If setup fails, inspect `data/setup.log`; a missing bootstrap Python
is recorded in `data/launcher.log`. An existing incomplete environment is never
replaced automatically. Agent panes require the updated sibling agentchattr bridge
files and its running server.
When a pane with `startSupportServices` enabled starts, it also starts the existing localhost dashboard
and IB Gateway tray helper if available. It does not open a browser, start Gateway,
or sign in. These independent services stay running after termgrid closes. The
dashboard keeps its own network configuration. The configured AI cmd pane enables these
startup tasks by default. The helper looks for
`AutoHotkey64.exe` on PATH, then falls back to `C:\Apps\AutoHotkey\v2\AutoHotkey64.exe`.
Set `TERMGRID_AHK_EXE` to choose another executable. Missing components or
an unrecognized dashboard port are reported in `data/termgrid.log`. Dashboard
startup output and Gateway tray script errors go to `data/launcher-support.log`.
`stop.bat` and `stop.bat --config ai.json` control their respective instances and refuse to stop running panes; add `--force` to stop them. The control
scripts stop only a server that proves ownership using its per-instance control file.

The data directories and ports are separate per launcher as described above. The underlying server also accepts `TERMGRID_DATA_DIR` and `TERMGRID_PORT` when run directly.
Pane definitions remain local to the instance's data directory. In the generic instance, open a workspace and choose Add pane to create a named Command Prompt or installed PowerShell pane, choose its working directory and optional startup command, and opt into auto-start. The pane's Configure control edits those choices; edits take effect on the next start and do not interrupt a running process. Shell executables are discovered again when a pane starts. Saved working directories are local paths; moving a portable installation may require editing them. Commands supplied here are intentionally executed by the chosen shell only on Create & start or a later opted-in automatic start. AI panes continue using their existing integration.

Terminal panes can optionally run as administrator. Administrator panes start only on request. Windows may request UAC consent or administrator credentials at that point, depending on Windows UAC policy. Declining leaves the pane stopped. Some policies allow elevation without asking. The shield in the pane header indicates an active elevated session. When shown, the UAC prompt identifies the Python or TermGrid executable, not the shell command. The development checkout and portable installation folder must be trusted: if another process can modify their code or bundled Python, that code can run with administrator privileges after consent. In particular, a folder writable by the signed-in user is also writable by other processes running as that user. An elevated pane accepts administrator commands through TermGrid. A local process that can obtain a TermGrid session token and satisfy its loopback/origin checks can control the pane; those checks do not isolate it from malicious processes running as the same user. A per-pane helper hosts the terminal and exits when its parent or connection closes.

The helper's terminal I/O has been tested at normal integrity. The portable helper and administrator shell have been tested from both an elevated terminal and a non-elevated terminal on a system configured to elevate administrators without prompting. UAC approval and refusal have not yet been verified on a machine whose policy prompts for consent.
Settings controls global theme, terminal font, scrollback and exit confirmation. Save applies the edited settings.
Adding or removing a pane automatically retiles its workspace. Moving a pane between
workspace tabs retiles both the source and destination, preserving the other panes'
reading order and clearing any maximized pane. Manual movement within a workspace
does not trigger retiling.
The portable archive targets Windows x64 and contains Python and the server runtime. Agent panes additionally need
agentchattr and the agent CLIs installed and configured; by default it finds the agentchattr
folder next to the termgrid folder, or uses `TERMGRID_AGENTCHATTR_DIR` as the full path to the
agentchattr checkout. Portable defaults save
location tokens instead of absolute paths and resolve them when the app starts. Move the folder
with its `data` directory to retain settings. The archive does not install or update agentchattr.
Tokens are supported at the beginning of command, working-directory and `pathPrepend` entries;
tokens inside other strings or environment values are not expanded.

To build the portable archive, use Windows x64 Python 3.13 with PyInstaller 6.16.0,
`regex==2026.11.15` and the pinned runtime dependencies installed. Download the official
`python-3.13.13-embed-amd64.zip`, then run
`python scripts/portable/build_portable.py --python-embed <path-to-zip> --output <output-directory>`.
The builder checks the embedded archive's SHA-256 and writes the portable zip and a
matching `.sha256` file. To verify a downloaded archive in PowerShell, run
`Get-FileHash -Algorithm SHA256 <path-to-portable-zip>` and compare its hash with the
accompanying `.sha256` file. Building and running from a clean PC without Python,
read-only media, and FAT/exFAT media remain unverified.
The portable build's authenticated CLI readiness, prompt responses and focus behavior on
the normal desktop have not been verified. An isolated full launch confirmed that all five
panes stayed running and four wrappers registered with a separate test chat.
If a terminal write remains blocked even after its process is stopped, its input gate
stays held and that pane cannot be restarted until the write returns.
The AI configuration starts cmd, Claude, Agy and eight Codex workers. Set a pane's `autoStart` to `false` in `ai.json` to leave it stopped. A fresh generic instance instead opens an empty workspace, with support services disabled; existing saved panes and workspaces are retained.
Agent prompt injection waits between bracketed paste and Enter: the default base
is 2 seconds plus 1 second per 1,000 characters, capped at an extra 8 seconds.
Set a pane's `injectDelay` from 0.5 to 10 seconds to adjust the base. Typing in
that pane waits for the whole delay, up to 18 seconds. Behavior for very long
prompts beyond the 2,676-character isolated test remains unverified.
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
behavior remain unverified. PTY bridge mode is enabled for the default agent panes; the existing
agentchattr Windows console path remains the default.

The optional screen dependency is unmodified pyte (LGPL-3.0); packaging and other
licenses are described in `docs/THIRD_PARTY.md`. Current client error codes and the
remaining server-catalog gap are in `docs/ERRORS.md`.

Run non-ConPTY unit tests with `python -m unittest discover -s tests`. For the
opt-in Windows ConPTY and launcher suite, run
`.venv\Scripts\python.exe tests\run_isolated.py` from an existing terminal or hidden process. It creates a
never-switched Windows desktop and verifies that the test child is on that desktop
before launching any test panes. The suite uses disposable data in the workspace's
`Temp` directory and a spare loopback port. Set `TERMGRID_TEST_TEMP` to use a different
test directory. Browser tests use Playwright's Chromium by default; set
`TERMGRID_TEST_BROWSER` to an installed Chromium-compatible browser executable.
The frontend must be present in `static/`; `TERMGRID_STATIC_DIR` can point to a
separate frontend worktree during integration.
