# TermGrid

TermGrid is a local Windows workspace for running a team of AI coding agents.
Give each agent a name, role, reporting line, and working instructions, then
launch the team and inspect each agent's terminal alongside your own shells.

## Long-term vision

The goal is to tightly couple **TermGrid** and **aiChat** into one unified,
rebranded local desktop app that **anyone who has managed a remote software
engineering team can intuitively operate**—using your own AI subscriptions or
API keys, without assembling complex agent frameworks.

| Layer | Human team analogy | Role in the unified product |
| --- | --- | --- |
| **Onboarding wizard** | **Hiring & org design** | Choose roles, reporting lines, and working agreements. |
| **Chatroom (`aiChat`)** | **Slack & conference rooms** | **Main view:** set outcomes, review work, and resolve blockers. |
| **Terminals (`TermGrid`)** | **Each worker's desk & computer** | **Background view:** runs quietly; step in only when you need to inspect or unblock someone. |

Today, `TermGrid` and `aiChat` are loosely coupled: TermGrid runs the onboarding
wizard, team directory, and terminal workstations while `aiChat` runs separately.
The long-term roadmap brings them together into one app (Windows first, then
macOS and Linux).

### Local files

Keep layouts, catalogs and team settings in `config/`. TermGrid saves view
preferences in `config/state/`. Logs, runtime locks, browser storage and
temporary files go under `logs/`. Keep this folder private. Source installs
use `data/.venv/` for Python. See [operations](docs/operations.md) before upgrading.

### Choose a window host per workspace

In `start.jsonc`, set `type` to `chrome` or `webview2` on each workspace.
Use `url` for a web page or `panes` for a terminal grid. For example,

```jsonc
{
  "workspaces": [
    { "workspace": "Tools", "type": "chrome", "panes": [] },
    { "workspace": "Docs", "type": "chrome", "url": "https://example.org/" },
    { "workspace": "Agents", "type": "webview2", "panes": [] },
    { "workspace": "Chat", "type": "webview2", "url": "http://127.0.0.1", "port": 8765 }
  ]
}
```

Build the [Windows host](desktop/README.md) with `dotnet build desktop -c Release`
before starting a profile that requests WebView2. Mixed profiles open one Chrome
app window and one WebView2 window sharing the same service. Each window lists
only its own workspaces. WebView2 supports detaching when two or more workspaces
are docked there. A WebView2-only profile does not require Chrome.

Untyped terminal grids and existing `"type": "web"` pages default to Chrome.
With WebView2 configured, both hosts use a fixed workspace list. Edit the layout
and restart the profile to change hosts or workspace membership. Visible theme
changes in another host may require reopening the window.

### Optional web workspaces

Add a web entry to the `workspaces` array in your layout (for example,
`start.jsonc`). Keep your existing terminal entries. This example assumes
the local app listens on port 8765. Use the port your app actually serves.

```jsonc
{
  "workspaces": [
    { "workspace": "Workspace", "panes": [] },
    { "workspace": "aiChat", "type": "web", "url": "http://127.0.0.1", "port": "8765" },
    { "workspace": "Docs", "type": "web", "url": "https://docs.example.org/guide" }
  ]
}
```

Use a distinct label for each tab and an absolute HTTP or HTTPS URL.
The optional port accepts a number or a decimal string from 1 to 65535.
Omit it when the URL already includes a port. Replace any old
`"type": "aiChat"` entry with `"type": "web"` and the service address.
TermGrid no longer discovers the port. It never starts or stops the site.

Only configure trusted sites. Keep credentials and secrets out of URLs.
Each site loads on first selection and stays open while you switch tabs.
Click inside the page to type. Use **Reload** to retry an offline site
or the address link to open it separately if the site blocks embedding.
Remove the entry to use the site separately. With no web entries, TermGrid
loads no embedded sites.

![Proposed workspace connecting the team directory, aiChat conversations and TermGrid terminals to a shared record of work](docs/diagrams/unified.svg)

- [Product vision](docs/vision.md) — the management workflow, three-part model, and roadmap.
- [Technical architecture](docs/architecture.md) — current runtime, team switching, and unified workspace design.
- [Team guide](docs/team-directory.md) — building a team, linking a project, and managing members.
- [Documentation index](docs/README.md) — full list of guides, references, and archived design docs.

## Quick start

> [!NOTE]
> TermGrid is under active development. Agent input delivery and screen-based
> activity detection are still being tested—keep your existing terminal setup available.

To include **Team Builder** in the tab bar, add an entry to the startup JSONC
`workspaces` array in the position you want. For example:

```jsonc
{ "workspace": "Team Builder", "type": "webview2", "url": "termgrid://team-builder" }
```

Use `"type": "web"` for the standard browser or `"chrome"` for an explicit Chrome host.
The label can be changed. Omitting this entry leaves the builder out of the tab bar.

To open only **Team Builder** from a Windows source checkout, double-click
`team-builder.bat` or run `start.bat --team-builder`. You can save teams to
the same directory as TermGrid without starting terminals or switching teams.
Use **Save draft** to resume later in the standalone builder. It uses its own
Chrome profile and loopback port 18791. Close its window to exit.

1. **Launch:** Run `start.bat` from a source checkout or extracted portable bundle
   to open the empty workspace in `config/default.jsonc` with built-in shell templates.
   - TermGrid opens the Chrome app window immediately with a startup progress
     screen while any startup hooks and the local service initialize, then loads
     the workspace in that same window.
   - Your first saved edit goes to `config/layouts/default.local.jsonc`, which
     later launches select automatically.
   - Pass `--config <path>` to launch a specific layout (use the same `--config`
     value with `stop.bat` and `restart.bat`; `stop.bat` requires `--force` when panes are running).
2. **Open a shell or build a team:**
   - Choose **Add Pane** to open a plain shell without `aiChat`.
   - Select the configured **Team Builder** workspace to configure an AI team offline through the wizard.
     Running live AI agents requires the corresponding provider CLIs, `aiChat`
     wrappers, and a separately configured chat service.

## Layouts and configuration

A layout (`.jsonc`) names its `profile`, `workspaces`, and `panes`, inheriting
shared defaults from `config/default.template.jsonc`:

- Use `name` for a single pane or `names` for multiple panes sharing a recipe.
- Set `template_file` to point to a custom pane catalog (relative to the layout
  or absolute), or omit it to use the built-in PowerShell/cmd/shell recipes.
- Try `start.bat --config config/example.config.jsonc` for an annotated example layout.
- Validate any layout without installing dependencies, opening a browser, or starting panes:

```powershell
python -m backend.launch_entry --config <layout.jsonc> --validate
```

See the [configuration reference](docs/readme-config.md) for full schema,
variable substitution (`${name}`, `${APP}`), precedence, and service readiness checks.

## Operations, packaging, and testing

- **Runtime & internals:** See [Operations, runtime, and internals](docs/operations.md) for
  profile locking, instruction sync (`--prepare-workspaces`, `--sync-instructions`,
  `--check-instructions`), diagnostics, the exact pane recovery API, UAC elevated
  panes, bracketed-paste injection, and the experimental PTY bridge.
- **Portable build:** See [Building the portable archive](docs/portable-build.md) for
  Windows x64 PyInstaller build steps and SHA-256 verification.
- **Errors & licenses:** See [Error codes](docs/ERRORS.md) and
  [Third-party components](docs/THIRD_PARTY.md).

### Quick test & lint commands

Run from the repository root:

- **JS unit tests:** `npm --prefix tests test`
- **Python lint:** `ruff check .`
- **Python unit tests & isolated ConPTY suite:** See [Running tests and lint](docs/operations.md#running-tests-and-lint).
