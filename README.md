# TermGrid

TermGrid is a local Windows workspace for running a team of AI coding agents.
Give each agent a name, role, reporting line and working instructions. Launch
the team and see each agent's terminal alongside your own shells.

**The long-term goal is to unite TermGrid and aiChat in one product.** Imagine
managing a remote engineering team through Slack. You give the team lead an
outcome, agree on what counts as done, and come back to a thread with the
implementation, review, test results and any decisions that need you.
You can open the relevant terminal when you want to investigate.

Today, TermGrid runs the terminals and manages team setup. aiChat runs separately.
Slack illustrates the working style. No Slack account is required.

![Proposed workspace connecting the team directory, aiChat conversations and TermGrid terminals to a shared record of work](docs/diagrams/unified.svg)

- [Product vision](docs/vision.md) follows a request from assignment through review.
- [Technical architecture](docs/architecture.md) diagrams the runtime, team switching and proposed integration.
- [Team guide](docs/team-directory.md) covers creating a team, selecting a project and managing members.

## Quick start

TermGrid is under development. Agent input delivery and screen-based activity
detection are still being tested. Keep your existing terminal setup available.

Run `start.bat` from a fresh source checkout or extracted portable bundle to open
the empty workspace in `config/default.jsonc` with the built-in shell templates. The first saved edit to the
shipped layout goes to `config/layouts/default.local.jsonc`, which unqualified
starts select on later runs. Pass `--config` to choose a specific layout.
Use the same `--config` value for `stop.bat` and `restart.bat`. Stop asks the
selected instance to shut down and requires `--force` when panes are running.

Choose **Add Pane** to open a shell without aiChat. Choose **Build a team** to
set up agents offline. Running AI agents requires the corresponding provider
CLIs, aiChat wrappers and a separately configured chat service.

## Layouts and configuration

A layout names its profile, workspaces, and panes. `name` creates one pane and
`names` creates several from a shared recipe. A string uses the recipe key as
the pane name. The layout's optional `template_file` selects a catalog relative
to the layout. An absolute catalog path also works. If the selector is omitted,
TermGrid offers PowerShell first, followed by cmd and Other, using the recipes in
`config/default.template.jsonc`.
Run `python -m backend.launch_entry --config <layout> --validate` to check the configuration
without installing dependencies, opening a browser, or starting a pane.
The selected layout inherits settings from the app directory's
`config/default.template.jsonc`. Explicit layout settings take precedence.
Try `start.bat --config config/example.config.jsonc` for an annotated layout that
uses the built-in catalog. See the [configuration reference](docs/readme-config.md)
for types, defaults, path bases and precedence.

The catalog owns executable paths, argument arrays, working directories and
pane capabilities. `${name}` is the original display name and can fill one argv
element even when it contains spaces. `${APP}` is the app directory. Catalog
variables can use the launching process's environment. Recipe `env` entries
apply to the launched process and its children. `requires` lists paths an
instantiated recipe needs, and `readyAfter` lists pane names that should finish
startup first. The default workspace starts empty and its shell recipes require
no aiChat integration.

### aiChat pane workspaces

Use these commands after restoring your personal aiChat layout and catalog.
The examples use the existing personal layout filename.
The profile requires an aiChat wrapper that supports `--inherit-cwd`. From the
TermGrid checkout, prepare the folders before starting the profile:

```powershell
python -m backend.launch_entry --config .\config\layouts\dchatroom.jsonc --prepare-workspaces
.\start.bat --config .\config\layouts\dchatroom.jsonc
```

Repeat preparation after editing the profile on disk to add or rename an AI pane. Each named AI
pane starts in `Temp/<pane name>` and uses `Temp/Scratch/<pane name>`
for scratch files. Preparation preserves existing files. As the workspace owner,
you maintain the persistent folders and instructions. Each agent removes its
own scratch files and worktrees after use. Place guidance in the corresponding
workspace according to the AI CLI's conventions.

### Managed pane instructions

To opt a named AI workspace into instruction sync, add an entry such as
`"instructions": {"master": "worker.md", "destination": "AGENTS.md"}`
to its catalog recipe alongside `"paneWorkspace": true`. Keep the role master
and shared `rules.md` beside the selected catalog. The supported destination
names are `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md`. TermGrid uses the selected
layout to find the panes, including groups defined with `names`. Shell panes
and recipes without the entry are skipped.

Run these commands from the TermGrid directory with its Python interpreter:

```powershell
python -m backend.launch_entry --config .\config\layouts\dchatroom.jsonc --sync-instructions
python -m backend.launch_entry --config .\config\layouts\dchatroom.jsonc --check-instructions
```

Use the sync command in a profile's startup hook to prepare the instructions
before starting panes, or run it directly to repair them. Both modes require
an explicit layout and run without launching TermGrid or invoking a startup
hook. Sync creates missing managed workspaces and their scratch directories,
combines the role master and shared rules, and saves each changed output
atomically. The generated header records the Git revision of the masters when
available, plus a SHA-256 of the combined text.

If a destination is hand-authored or edited since generation, sync leaves it
in place, writes a byte-for-byte backup to
`Temp/<pane name>/instructions-backup`, and reports both paths. Review the
original before moving it aside and rerunning sync. Keep the masters and
pane-root instructions up to date. Remove backups when you no longer need
them. Backups have no automatic expiry.

Check mode writes nothing. Exit codes are `0` for successful sync or a current
check, `1` for an unsafe or failed operation, `2` for invalid command usage,
and `3` when check mode finds missing scratch directories or missing,
outdated, or protected instructions.

## Service and profile data

Each TermGrid installation runs one service at a time. Reopening the same layout
reuses its service. Close TermGrid before opening a different standalone layout.
Use Teams to switch teams in place. The service keeps its PID and browser port
until exit. Windows releases the lock on `data/.termgrid-service.lock` even
after a crash. Its recorded PID is diagnostic and may be stale after exit.

Set `profile` in the selected JSONC layout to choose the data directory
`data/<profile>` under the application directory. Chrome user data lives there.
Launcher and service logs go to `data/logs/<profile>/`. Set `port` in the
layout to choose a fixed port. Leave it unset to select an available port automatically
from `min_port` through `max_port` in `config/default.template.jsonc`. A fixed port must
be available for the instance to start. TermGrid checks the selected layout
and private control token before stopping an instance.

### Diagnostics

Browser performance diagnostics are stored locally in
`data/logs/<profile>/diagnostics.jsonl`. TermGrid keeps the current log and one previous copy
(`diagnostics.jsonl.1`), up to 256 KiB each. Entries include the browser and
server UTC timestamps, a random page-load ID, a pane count, renderer or
long-task details, and the local app version when available. Diagnostics
contain no terminal output or user commands and are never uploaded.

Set `TERMGRID_SCREEN_PARSER_DIAGNOSTICS=1` in the TermGrid server process environment
to measure terminal screen parsing. The server writes CPU and wall time, interval
length (all in nanoseconds), bytes and calls by pane ID and session generation to
`data/logs/<profile>/screen-parser.jsonl`. It writes an interval every 30 seconds and
a final partial interval when a pane session or the server exits. The log retains
up to two 256 KiB files, with records limited to 1024 bytes. The measurements are
disabled by default.

To repeat the performance baseline on Windows, run
`python -m tests.benchmark_screen_parser --panes 13` from the repository root,
then repeat with `--panes 21`. The benchmark needs the server dependencies,
Playwright and Chrome. It uses a disposable profile and synthetic PTY output in
the three workspaces from `config/layouts/derek.jsonc`. Use `--expect-unbridged-disabled` when
testing the optimization that skips parsing for unbridged panes.

### Exact pane recovery

TermGrid exports `TERMGRID_INSTANCE_ID`, `TERMGRID_PANE_ID`, and
`TERMGRID_SESSION_GENERATION` to each pane's command. Capture all three at launch.
The instance ID changes when TermGrid restarts, and the generation changes on
every pane start.

Read the private token and confirm the `instanceId` in the instance data
directory's `.termgrid-control-<port>.json`. On that loopback port, use `X-Control-Token` with
`GET /api/control/panes/{paneId}` to preview the session and its live process
state. After confirmation, send the captured `instanceId` and
`sessionGeneration` in the JSON body of `POST /api/control/panes/{paneId}/stop`.
The pane stays in the layout. The outcome is `stopped` or `already_exited`.
A mismatched target returns HTTP 409. A stop that times out returns HTTP 504.
Allow at least 15 seconds for the stop request. Keep the control token private.

## Installation and runtime options

A source checkout creates a private `data/.venv` on first launch. It searches PATH
for Python 3.12 or newer, or uses the explicit `TERMGRID_SETUP_PYTHONW` path.
Setup installs the pinned dependencies and writes progress to `data/logs/setup.log`.
The normal launcher opens a standalone Chrome app window and accepts
`TERMGRID_BROWSER_PATH` for an alternate compatible browser executable.
`python -m backend.control start --config <layout>` starts the backend without
opening Chrome. Set `keep_running_without_browser` in a layout to keep its
backend and panes alive after the last client disconnects.

Terminal panes can optionally run as administrator. Administrator panes start only on request. Windows may request UAC consent or administrator credentials at that point, depending on Windows UAC policy. Declining leaves the pane stopped. Some policies allow elevation without asking. The shield in the pane header indicates an active elevated session. When shown, the UAC prompt identifies the Python or TermGrid executable, not the shell command. The development checkout and portable installation folder must be trusted: if another process can modify their code or bundled Python, that code can run with administrator privileges after consent. In particular, a folder writable by the signed-in user is also writable by other processes running as that user. An elevated pane accepts administrator commands through TermGrid. A local process that can obtain a TermGrid session token and satisfy its loopback/origin checks can control the pane; those checks do not isolate it from malicious processes running as the same user. A per-pane helper hosts the terminal and exits when its parent or connection closes.

The helper's terminal I/O has been tested at normal integrity. The portable helper and administrator shell have been tested from both an elevated terminal and a non-elevated terminal on a system configured to elevate administrators without prompting. UAC approval and refusal have not yet been verified on a machine whose policy prompts for consent.
Settings controls global theme, terminal font, scrollback and exit confirmation. Save applies the edited settings.
Adding or removing a pane automatically retiles its workspace. Moving a pane between
workspace tabs retiles both the source and destination, preserving the other panes'
reading order and clearing any maximized pane. Manual movement within a workspace
does not trigger retiling.
The portable archive targets Windows x64 and includes the TermGrid runtime,
shipped layouts, shared defaults, and shared catalog. Any external software
required by a pane recipe must be installed where the recipe expects it. Moving
the application folder preserves relative recipe paths, layouts and profile data.

See [Building the portable archive](docs/portable-build.md) for dependencies and build commands.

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
Derek's Codex workers wait for the Prime pane before starting. The default
layout opens an empty workspace with its shell recipes available through Add Pane.

Agent prompt injection is a bracketed paste (`ESC[200~` ... `ESC[201~`), a pause, then
Enter as a separate write. The pause is a base plus 1 second per 1,000 characters,
capped at an extra 8 seconds. The base is 2 seconds, or 1 second for Codex panes. Codex
panes also wait until the process has run for 5 seconds. Set a pane's `injectDelay`
from 0.5 to 10 seconds to change the base. Typing in a pane holds the paste until
1 second after the last keystroke, for up to 30 seconds, and typing during the pause
waits until Enter has been sent. Termgrid does not read the screen to confirm delivery.
Whether Codex queues a message that arrives mid-turn, and behavior for very long
prompts beyond the 2,676-character isolated test, remain unverified.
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

Run these commands from the checkout root.

- Run browser JavaScript unit tests with `npm --prefix tests test`.
- Check Python lint with `ruff check --config tooling/python/pyproject.toml .`.
  Ruff stores its cache under the ignored `data/.ruff_cache` directory.

Use 64-bit Python 3.13 and PowerShell from the checkout root. Create a
disposable virtual environment for tests, then install the locked runtime
dependencies and the `dev` dependency group, which includes the HTTP client
for Starlette's TestClient. Pip 25.1 or later supports `--group`.

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$testVenv = Join-Path $env:TEMP ("termgrid-tests-" + [guid]::NewGuid().ToString('N'))
py -3.13 -m venv $testVenv
$testPython = Join-Path $testVenv 'Scripts\python.exe'
& $testPython -m pip install 'pip>=25.1'
& $testPython -m pip install --require-hashes --only-binary=:all: -r .\scripts\setup\requirements.lock
& $testPython -m pip install --group .\tooling\python\pyproject.toml:dev
& $testPython -B -m unittest discover -s tests
```

For the opt-in Windows ConPTY and launcher suite, run
`& $testPython -B tests\run_isolated.py` from an existing terminal or hidden process. It creates a
never-switched Windows desktop and verifies that the test child is on that desktop
before launching any test panes. The suite uses disposable data in the workspace's
`Temp` directory and a spare loopback port. Set `TERMGRID_TEST_TEMP` to use a different
test directory. Browser tests use Playwright's Chromium by default; set
`TERMGRID_TEST_BROWSER` to an installed Chromium-compatible browser executable.
The frontend must be present in `static/`; `TERMGRID_STATIC_DIR` can point to a
separate frontend worktree during integration.
