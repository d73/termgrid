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

Keep layouts, catalogs and team settings in `config/`. TermGrid saves workspace layouts,
agent nicknames and view preferences in `config/state/`. Logs, runtime locks, browser storage and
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

## Personal themes and sounds

Settings opens on **Appearance**. Expand a sidebar group to switch sections, or press **Ctrl+K** to search across groups. **TermGrid → Terminal** combines input, history, and behavior controls. **Shared → Alerts & sounds** controls volume and links to chat alerts.

Use **Appearance → Browse themes** in TermGrid or **Settings → Appearance → Theme packs** in standalone aiChat. Preview display mode, fonts, palettes, and the terminal cursor in Appearance before choosing **Apply** or **Discard**. **Edit current theme** opens the Theme Editor in its own TermGrid tab.
Choose a built-in **Look & Feel** or click **Select** beside a saved theme in **Your Themes**.
The change takes effect immediately. Choose **Default** to return to the built-in appearance.

**Edit Current Theme** loads the selected theme. Use **Open CSS** to start with another file.
Hover over the sample to see matching CSS. Click to lock the highlight, then press **Esc** to unlock.
Orange marks the closest matching rule and blue marks related rules. Expand **Shared**, **aiChat**,
**TermGrid** or **Team Builder** to jump to a selector. Search with **Ctrl+F** and press **Enter** for the next match.
Click a color swatch to edit it. **Modified only** compares properties with the opened theme.
Use **Reset** beside a property to restore its original value, or **Undo** and **Redo** for recent edits.
**Save** (Ctrl+S) overwrites the open file in **Your Themes** without a prompt.
For built-in themes and CSS opened from outside the library, use **Save CSS As ...**
(Ctrl+Shift+S) to make an editable copy. Saving a copy adds it to
**Your Themes** without switching themes. Click **Select** to apply it or **×** to remove it.
Enter an existing user theme name and confirm to replace it. Replacing the active theme updates it immediately.
The [offline editor](static/design/Theme-Editor.html) downloads a CSS file when opened outside the app.

Use one optional comment at the top of a pack to control when it applies.
Choose `/* Theme-Mode: night */`, `/* Theme-Mode: day */`, or `/* Theme-Mode: both */`.
Packs without a mode work in both. If the current mode is unsupported,
choose whether to disable that pack temporarily or keep it visible. A disabled
pack returns automatically in its supported mode. Check **Do not ask again** to remember either choice in this browser. Use **Forget mode
choice for this pack** in Theme packs to clear it.
[Midnight Lake](static/design/Midnight-Lake.css) is a night-only example with an embedded
landscape for terminals, managed agents and aiChat.

Select a theme in TermGrid to theme the grid, Settings, aiChat and myDash together.
TermGrid stores installed CSS files in `data/theme-packs/`. Standalone aiChat
uses `theme-packs/` under its configured data directory. Each browser profile
and address remembers its selection. Selecting a legacy browser pack copies
it into the app's folder. Removing a file affects everyone using that folder.
The offline editor previews TermGrid and aiChat.

Use `.ui-theme` for palette defaults and `.ui-header`, `.ui-panel`, `.ui-content`
or `.ui-control` for surfaces. Prefix a role with `.app-termgrid`,
`.app-settings`, `.app-aichat` or `.app-mydash` to override only that product.
For example, give every header the same color except aiChat's.

```css
.ui-header { --ui-paper: #192534; --ui-ink: #ffffff; }
.app-aichat .ui-header { --ui-paper: #254b43; }
```

Run `node scripts/sync-design.cjs` after editing the shared compiler or example
packs to regenerate the editor and distribute the files to the sibling aiChat checkout.

- Use flat rules with colors, gradients or embedded PNG, JPEG, WebP and GIF
  backgrounds. Files can be up to 10 MiB, including up to 32 KiB of CSS outside
  embedded images. External URLs, fonts, layout rules and scripts are rejected.
- Group wallpaper targets with the same settings, for example
  `.wallpaper-teambuilder, .wallpaper-termgrid { background-image: url(picture-1); --opacity: 65%; }`.
  The editor creates picture tokens when you choose an image. Changing a
  slider splits the selected target from its group. The editor stores repeated
  wallpaper images once on export, even when the settings differ.
  You can also define `--wallpaper` or `--wallpaper-1` in `.ui-theme` and use
  `background-image: var(--wallpaper);` in wallpaper rules. Each target can
  appear only once. Fit accepts fill, fit, stretch or tile. Blur accepts
  integers from 0 to 24 and opacity accepts integers from 0 to 100.
- Set `--terminal-background: rgb(14 18 28 / 80%);` for 80% opacity, or use
  six-digit hex for an opaque fill. Below 100%, the grid and terminal tile
  let the workspace show through. At 0%, only the terminal fill disappears.
  Managed conversations use the `.ui-content` fill independently of the CLI
  background. Use Whole TermGrid for wallpaper behind both panes.
  Text, cursor, selection and ANSI colors
  use six-digit hex and stay independent of the background. Wallpaper layers
  accept both `--opacity: 80%;` and `--opacity: 80;`. Omitted
  colors follow the terminal palette. An image sits behind the terminal text.
- Open **Sound packs** under **Sounds** in TermGrid or **Alerts & Sounds** in aiChat.
  Choose a sound and replace its clip with an MP3, WAV or Ogg Vorbis file of
  up to 512 KiB and five seconds. **Restore original** removes the replacement.
  The existing alert mode, mute, volume and output device still apply.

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
