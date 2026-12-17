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

### Optional aiChat workspace

By default, open aiChat in its own browser window. To also open the running
room in TermGrid, add an entry with `"type": "aiChat"` to the existing
`workspaces` array in your layout (for example, `start.jsonc`).

```jsonc
{
  "workspaces": [
    { "workspace": "Workspace", "panes": [] },
    { "workspace": "aiChat", "type": "aiChat" }
  ]
}
```

Keep your existing terminal entries. The workspace name is a label you
can change. The type opts in to a single dedicated chat workspace without
terminal panes. Remove that entry to return to browser-only use. The
standalone browser remains available in either case.

Select the chat tab and click the composer to type. Switching back to a
terminal tab preserves your unsent chat draft. TermGrid reads the Windows controller's
`data/web-port-runtime.json` under the catalog's `CHATROOM_DIR` (default
`../aiChat`) and checks the local room before opening it. If aiChat is
offline, start it and select **Retry**. After a port change, reload TermGrid
to allow the new local address. Selecting a tab never starts or stops a server.

![Proposed workspace connecting the team directory, aiChat conversations and TermGrid terminals to a shared record of work](docs/diagrams/unified.svg)

- [Product vision](docs/vision.md) — the management workflow, three-part model, and roadmap.
- [Technical architecture](docs/architecture.md) — current runtime, team switching, and unified workspace design.
- [Team guide](docs/team-directory.md) — building a team, linking a project, and managing members.
- [Documentation index](docs/README.md) — full list of guides, references, and archived design docs.

## Quick start

> [!NOTE]
> TermGrid is under active development. Agent input delivery and screen-based
> activity detection are still being tested—keep your existing terminal setup available.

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
   - Choose **Build a team** to configure an AI team offline through the wizard.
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
- **Python lint:** `ruff check --config tooling/python/pyproject.toml .`
- **Python unit tests & isolated ConPTY suite:** See [Running tests and lint](docs/operations.md#running-tests-and-lint).
