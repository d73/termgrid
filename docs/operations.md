# Operations, runtime, and internals

This guide covers TermGrid's service lifecycle, workspace instruction sync, diagnostics, recovery APIs, security notes, and testing commands.

## Service and profile data

Each TermGrid installation runs one service at a time. Reopening the same layout reuses its service; close TermGrid before opening a different standalone layout, or use **Teams** to switch teams in place.

- **Locking:** The service keeps its PID and browser port until exit. Windows releases the lock on `logs/runtime/.termgrid-service.lock` even after a crash (its recorded PID is diagnostic and may be stale after exit).
- **Profile autosave** writes workspace names, order, pane placements, splits, launch settings, nicknames and preferences to `config/state/<profile>/layout-session.json` after completed edits. This local file can contain shell commands and paths. Keep secrets out of startup commands. The generated team files stay unchanged.
- **Agent nicknames** are local to a profile. Double-click a pane title or focus the header and press F2. Clear the nickname to show the original name. Chat handles, roles and folders stay fixed.
- **External changes** to the source layout or catalog invalidate the saved workspace snapshot. Preferences such as Steer or Queue still apply. A stale window stops saving on conflict. Record pending changes before reopening. Legacy `data/<profile>/layout-session.json` files remain readable.
- **Upgrades:** Stop the old service before switching versions. The new version detects the previous locks and can stop an older running profile. Finish interrupted team edits on the previous version first. Old logs and Chrome profiles stay in place. Chrome starts a fresh profile under `logs/runtime/`, so embedded sites may require sign-in again.
- **Privacy:** Keep `logs/` private. It includes live control records, browser storage, temporary drafts and team recovery records. Avoid clearing it while running or during recovery. Share only reviewed diagnostics.
- **Profiles & logs:** Set `profile` in a JSONC layout to choose `logs/runtime/<profile>/` under the application directory (where Chrome user data lives). Launcher and service logs go to `logs/<profile>/`.
- **Ports:** Set `port` in the layout to choose a fixed port, or leave it unset to select an available port from `min_port` through `max_port` in `config/default.template.jsonc`. A fixed port must be available for the instance to start. TermGrid checks the selected layout and private control token before stopping an instance.

## Installation and runtime options

- **Source checkout setup:** First launch creates a private `data/.venv`. Setup searches `PATH` for Python 3.12+ (or uses `TERMGRID_SETUP_PYTHONW`), installs pinned dependencies, and writes progress to `logs/setup.log`.
- **Browser window:** The normal launcher opens a standalone Chrome app window and accepts `TERMGRID_BROWSER_PATH` for an alternate compatible browser executable.
- **Headless backend:** Run `python -m backend.control start --config <layout>` to start the backend without opening Chrome. Set `keep_running_without_browser` in a layout to keep its backend and panes alive after the last client disconnects.
- **Grid retiling & settings:** **Settings** controls global theme, terminal font, scrollback, and exit confirmation. Adding or removing a pane automatically retiles its workspace; moving a pane between workspace tabs retiles both source and destination, preserving reading order and clearing any maximized pane. Manual movement within a workspace does not trigger retiling.

### Administrator panes and UAC

Terminal panes can optionally run as administrator on request. Depending on Windows UAC policy, Windows may prompt for consent or administrator credentials; declining leaves the pane stopped. The shield icon in the pane header indicates an active elevated session. When shown, the UAC prompt identifies the Python or TermGrid executable rather than the shell command.

> [!IMPORTANT]
> Keep the development checkout and portable installation folder in a trusted location. Any process that can modify the code or bundled Python can run with administrator privileges after UAC consent (a folder writable by the signed-in user is writable by other processes running as that user). Likewise, a local process running as the same user that obtains a TermGrid session token and satisfies loopback/origin checks can send commands to an elevated pane.

A per-pane helper hosts the terminal and exits when its parent or connection closes. Helper terminal I/O and administrator shells have been verified under normal integrity and auto-elevation policies; interactive UAC consent/refusal prompts have not yet been verified.

### Portable archive notes

The portable archive targets Windows x64 and bundles the TermGrid runtime, shipped layouts, shared defaults, and shared catalog. Moving the application folder preserves relative recipe paths, layouts, and profile data. External software required by custom pane recipes must be installed separately.

See [Building the portable archive](portable-build.md) for build commands and SHA-256 verification. Running from a clean PC without Python, read-only media, FAT/exFAT media, and desktop focus/CLI readiness in the portable build remain partially unverified.

## aiChat pane workspaces and instruction sync

TermGrid creates missing pane and scratch folders when a standalone profile starts. Profiles with a startup command still handle their own workspace setup. To prepare folders in advance, run the following commands.

```powershell
python -m backend.launch_entry --config <layout.jsonc> --prepare-workspaces
.\start.bat --config <layout.jsonc>
```

Each named AI pane starts in `Temp/<pane name>` and uses `Temp/Scratch/<pane name>` for scratch files; preparation preserves existing files.

### Managed pane instructions

To opt a named AI workspace into instruction sync, add `"instructions": {"master": "worker.md", "destination": "AGENTS.md"}` to its catalog recipe alongside `"paneWorkspace": true`. Keep role masters and shared `rules.md` beside the selected catalog. Supported destination names are `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md`.

```powershell
python -m backend.launch_entry --config <layout.jsonc> --sync-instructions
python -m backend.launch_entry --config <layout.jsonc> --check-instructions
```

- **Sync mode** creates missing managed workspaces and scratch directories, combines the role master and shared rules, and saves changed outputs atomically with a header recording the masters' Git revision (when available) and SHA-256. If a destination was hand-authored or edited since generation, sync leaves it in place, writes a byte-for-byte backup to `Temp/<pane name>/instructions-backup`, and reports both paths. Backups have no automatic expiry.
- **Check mode** writes nothing. Exit codes: `0` (current/success), `1` (unsafe or failed), `2` (invalid usage), `3` (missing scratch directories or missing/outdated/protected instructions).

## Diagnostics and benchmarks

- **Browser performance diagnostics:** Stored locally in `logs/<profile>/diagnostics.jsonl` (rotated with `diagnostics.jsonl.1`, up to 256 KiB each). Entries record UTC timestamps, a random page-load ID, pane count, renderer/long-task details, and local app version. They contain no terminal output or user commands and are never uploaded.
- **Screen parser diagnostics:** Set `TERMGRID_SCREEN_PARSER_DIAGNOSTICS=1` in the server environment to log CPU/wall time (ns), interval length, bytes, and calls per pane ID and session generation to `logs/<profile>/screen-parser.jsonl` (30-second intervals + final interval on exit; up to two 256 KiB files, 1024-byte max record). Disabled by default.
- **Performance baseline benchmark:** Run `python -m tests.benchmark_screen_parser --panes 13` (and `--panes 21`) from the repo root (requires server dependencies, Playwright, and Chrome). Use `--expect-unbridged-disabled` when testing the optimization that skips parsing for unbridged panes.

## Exact pane recovery API

TermGrid exports `TERMGRID_INSTANCE_ID`, `TERMGRID_PANE_ID`, and `TERMGRID_SESSION_GENERATION` to each pane's command (capture all three at launch; instance ID changes on TermGrid restart, generation changes on every pane start).

1. Read the private token and confirm `instanceId` in the instance data directory's `.termgrid-control-<port>.json`.
2. Send `GET /api/control/panes/{paneId}` on that loopback port with `X-Control-Token` to preview the session and live process state.
3. Send `POST /api/control/panes/{paneId}/stop` with `instanceId` and `sessionGeneration` in the JSON body.

The pane stays in the layout. Outcome is `stopped` or `already_exited`. A mismatched target returns HTTP 409; a timeout returns HTTP 504 (allow at least 15 seconds). Keep the control token private.

## Agent communication

TermGrid owns the provider process. The aiChat wrapper authenticates to the
loopback bridge and exchanges versioned status and commands. Only the active
writer can send commands. The host removes bridge credentials from the
provider environment. Agent panes reject terminal input and screen requests.

Install compatible versions of both applications before starting the team.
If the bridge cannot connect, check the saved profile and registration before
retrying a prompt. See [managed agents](managed-agents.md) for recovery.

See [THIRD_PARTY.md](THIRD_PARTY.md) for license details and [ERRORS.md](ERRORS.md) for current client error codes.

## Running tests and lint

Run these commands from the repository root:

- **Browser JS unit tests:** `npm --prefix tests test`
- **Python tool caches** — Run `ruff check .` or `python -m pytest` from the checkout. The root `pyproject.toml` puts their caches in `logs/.ruff_cache/` and `logs/.pytest_cache/`. The dependency manifest stays in `tooling/python/`.
- **Python unit tests (PowerShell, 64-bit Python 3.13):**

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

- **Isolated Windows ConPTY & launcher suite (opt-in):** Run `& $testPython -B tests\run_isolated.py` from an existing terminal or hidden process (uses a never-switched Windows desktop, disposable `Temp` data, and a spare loopback port; override with `TERMGRID_TEST_TEMP`, `TERMGRID_TEST_BROWSER`, or `TERMGRID_STATIC_DIR`).
