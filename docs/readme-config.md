# TermGrid configuration reference

This page covers every option, allowed value and data structure used in TermGrid configuration files.

Sources of truth: [backend/layout_config.py](../backend/layout_config.py) (layouts and catalogs), [backend/config_defaults.py](../backend/config_defaults.py) (shared defaults), [static/settings-preferences.js](../static/settings-preferences.js) (settings).

**Contents**

1. [File format (JSONC)](#1-file-format-jsonc)
2. [The three kinds of configuration file](#2-the-three-kinds-of-configuration-file)
3. [How a user layout depends on `./config`](#3-how-a-user-layout-depends-on-config)
4. [Layout file reference](#4-layout-file-reference)
5. [Shared defaults reference](#5-shared-defaults-reference-configdefaultjsonc)
6. [Template catalog reference](#6-template-catalog-reference)
7. [Pane recipe fields](#7-pane-recipe-fields)
8. [Variables and `${...}` substitution](#8-variables-and--substitution)
9. [Services (readiness checks)](#9-services-readiness-checks)
10. [Workspace grid layout](#10-workspace-grid-layout)
11. [IDs, names and limits](#11-ids-names-and-limits)
12. [How a pane is resolved (worked example)](#12-how-a-pane-is-resolved-worked-example)
13. [Selecting and validating a layout](#13-selecting-and-validating-a-layout)

---

## 1. File format (JSONC)

- UTF-8, optional BOM.
- `//` line comments and `/* ... */` block comments are allowed.
- Trailing commas in objects and arrays are accepted.
- Errors are reported as `<file>:<line>:<column>: <message>`.
- Layout and catalog setting names use letters, digits and underscores, with a letter or underscore first. Unused settings are preserved. TermGrid still validates required fields, values it uses and references to templates, services and variables. A typo in an optional setting can leave its default in effect.
- The Python loader remembers direct reads of recipe and preference names across reloads in the same process. This history is diagnostic only. It does not determine which settings are allowed.
- When TermGrid saves edits made in the browser, it patches the original text in place, so your comments and formatting are kept.

## 2. The three kinds of configuration file

| Kind | Location | Purpose |
|---|---|---|
| **Layout** | Shipped startup layout at `config/default.jsonc`, annotated example at `config/example.config.jsonc`, and operator layouts such as `config/layouts/default.local.jsonc` | Selected with `--config`. Declares workspaces and panes, plus optional settings overrides. One per profile. |
| **Shared defaults** | `config/default.template.jsonc` | Always loaded. Supplies the port range, default settings, and the fallback template catalog. |
| **Template catalog** | `config/default.template.jsonc` by default, or the file named by `template_file` | Defines reusable pane recipes (`pane_templates`), plus `template_types`, `variables` and `services`. |

## 3. How a user layout depends on `./config`

A layout never stands alone: it **always** reads `config/default.template.jsonc`, and it reads **exactly one** template catalog.

```
config/layouts/my-profile.jsonc ──template_file──▶ config/my-templates.jsonc
               │
               └──always────────────────────────▶ config/default.template.jsonc

config/default.jsonc (no template_file) ──▶ config/default.template.jsonc
```

| What | Source |
|---|---|
| `min_port` / `max_port` | `config/default.template.jsonc`, always. A layout cannot set these. |
| `port` | Layout `port` if given, else the first free port in `min_port..max_port`. |
| `settings` | `config/default.template.jsonc` `settings`, then layout `settings` override them key by key (shallow merge). |
| `pane_templates`, `template_types`, `variables`, `services` | Layout **without** `template_file`: `config/default.template.jsonc`. Layout **with** `template_file`: that file, plus any stock entries it names in `extends`. |
| `${APP}` | The application root folder (where `start.bat` lives). |
| Runtime directory | `<APP>/logs/runtime/<profile>`. Not configurable. |

> **A layout can explicitly select the built-in catalog.** If a layout selects a different file, the templates in `config/default.template.jsonc` (`cmd`, `powershell`, `other`, `command_shell`) are **not** available to it unless the catalog asks for them with [`extends`](#extends-reuse-stock-templates). Nothing is inherited implicitly, so new stock templates never appear in your pane picker on their own.
>
> Settings and the port range still come from `config/default.template.jsonc` even when `template_file` is set.

**Settings merge example**

```jsonc
// config/default.template.jsonc
"settings": { "theme": "system", "fontSize": 14, "rightClick": "menu", "copyOnSelection": false /* ... */ }

// config/layouts/my-profile.jsonc
"settings": { "rightClick": "paste", "copyOnSelection": true }

// effective
{ "theme": "system", "fontSize": 14, "rightClick": "paste", "copyOnSelection": true /* ...every other default... */ }
```

**Path resolution**

- `template_file` is relative to the **layout** file's folder.
- Relative paths inside a recipe (`cwd`, `requires`, `pathPrepend`, a relative `executable`) are relative to the **catalog** file's folder, including recipe fields you override from the layout.
- A recipe without `cwd` starts in the **parent** of the application folder.

## 4. Layout file reference

Select a layout JSONC file with `--config`. Allowed top-level fields (anything else is an error):

| Field | Type | Default | Description |
|---|---|---|---|
| `profile` | string | layout file name without extension (`my-profile.jsonc` → `my-profile`) | Selects the data directory `<APP>/data/<profile>` and identifies the running instance. 1–48 of `[A-Za-z0-9_-]`. Lower-cased on Windows; device names (`con`, `prn`, `aux`, `nul`, `com1`–`com9`, `lpt1`–`lpt9`) are rejected. |
| `port` | integer 1–65535 | auto from `config/default.template.jsonc` range | Fixed HTTP port, tried on its own. |
| `template_file` | string | `config/default.template.jsonc` is the catalog | Path (relative to this layout) of the template catalog. |
| `keep_running_without_browser` | boolean | `false` | Keep the server running after the last browser tab closes. |
| `startup_cmd` | nonempty array of strings | omitted | Run an executable once before a new profile instance starts its panes. |
| `workspaces` | array | **required** | At least one [workspace](#4a-workspace-object). |
| `activeWorkspace` | string | first workspace's ID | **ID** (not name) of the workspace shown first. The browser editor writes this for you. |
| `settings` | object | `{}` | Overrides of `config/default.template.jsonc` settings. See [4c](#4c-settings). `version`, `workspaces` and `activeWorkspaceId` are reserved and rejected. |

```jsonc
{
  "profile": "my-profile",
  "port": 8795,
  "keep_running_without_browser": false,
  "workspaces": [
    { "workspace": "Consoles", "panes": ["cmd", { "name": "PowerShell", "template": "powershell" }] }
  ],
  "settings": { "rightClick": "paste" }
}
```

### Startup command

Use one JSON string per argument. The first element is a local executable path (a
`.exe` on Windows). An absolute path is used directly. A relative path is resolved
from the TermGrid application folder, which is also the command's working directory.
TermGrid passes the arguments directly to the executable. Spaces within an argument
need only normal JSON quoting. The command inherits the TermGrid service's environment.
TermGrid sets `TERMGRID_INSTANCE_CONFIG` to the absolute path of the selected layout
in that environment.

```jsonc
"startup_cmd": ["./data/.venv/Scripts/python.exe", "./scripts/example hook.py", "one argument"]
```

TermGrid waits up to 30 seconds. A timeout, failure to start, or nonzero exit prevents
pane startup and reports the cause with recent command output when available. The
command runs hidden on Windows. Use a foreground command that waits for any work it
starts before returning. On Windows, TermGrid stops the command's process tree on
timeout. Starts that reuse an already running profile skip the hook.

Validation and workspace preparation inspect configuration without executing the
command. With a hook configured, validation allows missing managed pane workspace
directories so the command can provision them. Startup checks those directories again
before opening the service. Keep the command and its arguments in a trusted local
profile and keep secrets out of its arguments and environment.

### Windows launcher and aiChat rules

Run [launch-termgrid.ahk](../config/launch-termgrid.ahk) with AutoHotkey v2.
The old `launch-termgrid-aichat.ahk` shortcut still works. The picker remembers
the last successful selection and displays the room status for each selected profile.
The action and browser controls override the profile for one launch.

The picker reads `launcher.aiChat` from `config/default.template.jsonc`.
Override individual keys at the top level of a layout, for example

```jsonc
"launcher": {
  "aiChat": {
    "action": "startIfNeeded",
    "url": "http://127.0.0.1:8338",
    "openBrowser": false
  }
}
```

- `startIfNeeded` reuses a ready room or starts a stopped room.
- `restart` asks before restarting an active room. A stopped room starts normally.
- `none` or `enabled: false` selects TermGrid only. The picker skips the room probe,
  controller and browser. Pane service requirements still apply.
- `url` must be an HTTP origin on localhost or 127.0.0.1 with port 1024–65535.
  Match aiChat's listening port. Changing this setting does not reconfigure aiChat
  or web workspaces. The picker checks `/api/ready` and rejects unexpected responses.
- `directory` defaults to `${CHATROOM_DIR}` and must contain `windows/server_ctl.ps1`
  for startup or restart. Only use trusted profiles and controllers.
- `rulesFile` defaults to an optional `${config_dir}/rules.txt` beside the layout.
  Set it to `null` to keep saved rules. A custom filename must exist. Relative
  paths resolve beside the layout. Launcher paths also support `${APP}`.

When a room is already running and the profile supplies rules, choose Yes to
restart and import the file, No to keep the running room and its existing rules,
or Cancel to return to the picker. The picker cannot compare authenticated live
rules, so it asks even if the file is unchanged. aiChat validates rule contents
during startup. Use **View log** for picker errors in `logs/picker.log`.

To migrate a profile with a legacy `*_rules_file` setting, place its rules in
`rules.txt` beside the layout and remove the field. The combined launcher
rejects profiles with the old field before restarting the room.

Starts and restarts of TermGrid alone leave the room's rules as they are.
aiChat accepts an explicit `--rules-file` argument when starting it directly.

To look up the selected path without starting either application, run
`python -B -m backend.rules_file_lookup --config <layout>` from the TermGrid
folder. The command returns empty output when `rules.txt` is absent.

### 4a. Workspace object

An element of `workspaces`.

| Field | Type | Default | Description |
|---|---|---|---|
| `workspace` | string | **required** | Tab title. Unique (case-insensitive) within the layout. |
| `id` | string | derived from the name | Explicit ID (1–48 of `[A-Za-z0-9_-]`). The editor stores one after a rename so the existing layout is kept. |
| `panes` | array | **required** (may be empty) | [Pane entries](#4b-pane-entry). |
| `layout` | object | auto-tiling | Grid rectangle per pane ID; see [section 10](#10-workspace-grid-layout). If present it must list **every** pane ID in this workspace and nothing else. |
| `maximized` | string \| null | `null` | Pane ID shown maximized. Must be a pane in this workspace. |

### 4b. Pane entry

An element of a workspace's `panes`. Three forms:

```jsonc
// (A) Bare string: template name = pane name
"cmd"

// (B) Single pane
{ "template": "claude", "name": "Claude" }
{ "template": "codex-worker", "name": "c1", "id": "Worker1", "readyAfter": ["Prime"] }
{ "template": "codex-leader", "name": "Kasparov", "job_title": "Reviewer" }

// (C) Group: several panes from one template; ${name} becomes each entry in turn
{ "template": "claude", "names": ["Worker1", "Worker2"] }
```

| Field | Type | Description |
|---|---|---|
| `template` | string | **Required** (forms B, C). A key of the catalog's `pane_templates`. |
| `name` | string | Form B. Display name; also the value of `${name}` in the recipe. |
| `names` | string[] | Form C, at least one. Use exactly one of `name` / `names`. |
| `id` | string | Form B only (groups cannot set IDs). Explicit pane ID. |
| `job_title` | string | Forms B and C. A role master stem such as `Reviewer`, with a leading ASCII letter followed by letters, digits, underscores or hyphens. `rules`, Windows reserved filenames, and `Worker1` through `Worker8` are reserved. A group applies the title to every member. |
| *any recipe field* | — | Any [pane recipe field](#7-pane-recipe-fields) overrides the template for this pane only, e.g. `readyAfter`, `autoStart`, `args`, `env`, `cwd`. |

### 4c. Settings

Used in layout `settings` and `config/default.template.jsonc` `settings`. The allowed values below are the ones the Settings dialog and settings import accept. Browser edits apply to the running session. To change startup defaults, edit the layout or the shared settings file.

| Key | Allowed values | Default | Description |
|---|---|---|---|
| `theme` | `"system"` \| `"light"` \| `"dark"` | `"system"` | Application color scheme. |
| `fontSize` | integer 10–32 | `14` | Terminal text size in pixels. |
| `fontFamily` | `"Consolas"` \| `"Cascadia Mono"` \| `"JetBrains Mono"` \| `"Fira Code"` \| `"monospace"` | `"Consolas"` | Terminal typeface. |
| `terminalPalette` | `"dark-slate"` \| `"match-app"` \| `"high-contrast"` \| `"light"` | `"dark-slate"` | Terminal colors. |
| `cursorStyle` | `"block"` \| `"bar"` \| `"underline"` | `"block"` | Cursor shape. |
| `cursorBlink` | boolean | `true` | Blink the cursor. |
| `multilinePasteGuard` | boolean | `false` | Ask before pasting multiple lines. |
| `rightClick` | `"menu"` \| `"paste"` | `"menu"` | Right-click behavior. |
| `attentionAlert` | `"mute"` \| `"visual"` \| `"bell"` | `"mute"` | Terminal bell behavior. |
| `scrollback` | integer 100–100000 | `5000` | Lines kept per terminal. |
| `confirmExit` | boolean | `true` | Confirm before closing or reloading the browser while panes are placed. |
| `copyOnSelection` | boolean | `false` | Copy selected terminal text automatically. |

## 5. Shared defaults reference (`config/default.template.jsonc`)

Allowed top-level fields: `min_port`, `max_port`, `settings`, `variables`, `template_types`, `pane_templates`, `services`.

| Field | Type | Description |
|---|---|---|
| `min_port`, `max_port` | integer 1024–65535, **required** | Inclusive auto-port range; `min_port <= max_port`. |
| `settings` | object, **required** | Default settings; same keys as [4c](#4c-settings). |
| `variables`, `template_types`, `pane_templates`, `services` | optional | Same as a [catalog](#6-template-catalog-reference). Used directly by layouts without `template_file` and as the source for catalogs that use `extends`. |

Built-in templates shipped here: `cmd`, `powershell`, `other` (custom command), and the template type `command_shell`.

## 6. Template catalog reference

The file named by a layout's `template_file`. Allowed top-level fields: `extends`, `variables`, `template_types`, `pane_templates`, `services`. (`settings`, `min_port` and `max_port` are **not** allowed in a catalog.)

| Field | Type | Description |
|---|---|---|
| `extends` | object | Optional. Names stock entries to reuse from `config/default.template.jsonc`; see [below](#extends-reuse-stock-templates). |
| `variables` | object name → string | Usable as `${NAME}`. Names match `[A-Za-z_][A-Za-z0-9_]*`; `APP` and `name` are reserved. Values may reference other variables and environment variables. |
| `template_types` | object name → partial recipe | Bases used through `template_type`. Types can inherit from other types; cycles are errors. Not shown in the UI. |
| `pane_templates` | object name → recipe | Required for selected catalogs without `extends`. The names layouts put in `template` and the Add Pane picker shows. After inheritance every pane template must have `executable`. |
| `services` | object name → service | Readiness checks; see [section 9](#9-services-readiness-checks). |

```jsonc
{
  "variables": { "CHATROOM_DIR": "${APP}/../aiChat" },
  "template_types": {
    "ai_wrapper": {
      "executable": "${CHATROOM_DIR}/.venv/Scripts/python.exe",
      "cwd": "${CHATROOM_DIR}",
      "ptyBridge": true
    },
    "codex_wrapper": { "template_type": "ai_wrapper", "icon": "codex" }
  },
  "pane_templates": {
    "codex-worker": {
      "template_type": "codex_wrapper",
      "args": ["${CHATROOM_DIR}/scripts/wrapper.py", "codex", "--name", "${name}"]
    }
  }
}
```

### `extends`: reuse stock templates

A catalog selected through `template_file` can reuse named entries from `config/default.template.jsonc`. The array form inherits stock definitions as written.

```jsonc
{
  "extends": {
    "pane_templates": ["cmd", "powershell", "other"]
  }
}
```

For `pane_templates` and `template_types`, you can also map each stock name to an override object. This example changes the label of `cmd` and inherits `powershell` and `other` unchanged.

```jsonc
{
  "extends": {
    "pane_templates": {
      "cmd": { "label": "Command Prompt" },
      "powershell": {},
      "other": {}
    }
  }
}
```

- **Source.** `config/default.template.jsonc` supplies the stock entries and disallows `extends`, so catalog inheritance cannot chain.
- **Selection.** `pane_templates` and `template_types` accept an array of unique names or a `{name: overrides}` object. `variables` and `services` accept arrays of unique names. The picker shows locally defined pane templates first, followed by pane templates inherited through `extends`.
- **Field overrides.** Override objects accept normal recipe fields except `template_type`. The merge is shallow. Each override replaces the whole field value, including arrays and objects. An empty object inherits the entry unchanged.
- **Dependencies.** The loader follows the selected pane templates' and types' `template_type` chains. It imports stock variables referenced by selected or imported entries, including services and overrides, and follows references transitively through variable values. For example, `cmd` brings in `command_shell`. Dependencies do not add picker entries. Environment values expand in the extending catalog's environment. Environment variables and the built-ins `${APP}`, `${name}` and `${scratch}` do not trigger stock imports.
- **Local definitions.** A local entry replaces an array selection or imported dependency of the same name as a whole. A name selected through an override object cannot also be defined locally. Local variables take precedence over imported stock variables.
- **Relative paths.** Relative paths in inherited recipes resolve from the extending catalog's folder.
- **Omitting `extends`.** A selected catalog loads as a self-contained catalog. A layout without `template_file` uses `config/default.template.jsonc` as its catalog.

The loader reports these errors with the file, line, and column.

- `extends` in `config/default.template.jsonc`.
- A top-level `extends` value that is not an object, an unknown section, an invalid section value, or a non-string name in an array.
- A duplicate array name or a name missing from the matching section of `config/default.template.jsonc`.
- An override value that is not an object, an invalid setting name, or a field value of the wrong type.
- `template_type` in an override.
- A name that has both an override object and a local definition.
- A pane template that still lacks `executable` after inheritance.

Errors in inherited fields point to the stock definition. Errors in override fields point to the override. Errors raised while loading a selected catalog also identify the layout's `template_file` selector. The `extends` error in `config/default.template.jsonc` is reported when the shared defaults are loaded, before the layout selects a catalog.

**Inheritance** (`template_type`) is a shallow merge: child fields replace parent fields entirely (arrays and objects are not combined). The one exception is `argsAppend`: an array whose entries are added after the inherited `args`, at any level of the chain. It needs an `args` array from a parent type and cannot be combined with `args` in the same entry. `config/default.template.jsonc` ships `ai_wrapper`, `claude_wrapper`, `antigravity_wrapper`, `codex_wrapper`, `codex_leader` and `codex_worker` for `extends.template_types`; a recipe selects one with `template_type` and adds its model flags with `argsAppend`.

```
final = type chain (outermost first) | pane_template | layout pane-entry overrides
```

Example: `ai_wrapper` → `codex_wrapper` → `codex-worker` → `{ "readyAfter": ["Prime"] }` in the layout.

## 7. Pane recipe fields

Valid in `template_types`, `pane_templates`, and as per-pane overrides in a layout. Substitution applies to string values. The pane's `startupCommand` is literal shell source. `template_type` is only valid in catalogs.

| Field | Type | Default | Description |
|---|---|---|---|
| `executable` | string \| `{ "findOnPath": string[] }` | **required** in each final pane template | String: absolute path, path relative to the catalog folder, or a bare name searched on PATH. `findOnPath`: candidates tried in order; first found wins. The search uses `pathPrepend`, then `env.PATH` if set, else the process PATH. |
| `args` | string[] | `[]` | Command-line arguments. Each element is one argument (empty strings allowed). Command = `[executable, ...args]`. |
| `cwd` | string | parent of the app folder | Working directory; must exist. |
| `paneWorkspace` | boolean | `false` | Catalog recipes only. Requires `cwd` at sibling `Temp/<pane name>` and scratch at `Temp/Scratch/<pane name>`. Standalone launches without a startup command create missing directories automatically. Use `--prepare-workspaces` to create them in advance. |
| `env` | object string → string | `{}` | Extra environment variables for the process. |
| `pathPrepend` | string[] | `[]` | Folders added to the front of PATH (also used to find `executable`). |
| `requires` | string[] | `[]` | Paths that must exist; otherwise the layout fails to load with `required path does not exist`. |
| `requiresServices` | string[] | `[]` | Service names from the catalog's `services`. The pane waits for each check before auto-starting. |
| `readyAfter` | string \| string[] | — | Pane names or IDs that must start first. If a prerequisite has `ptyBridge`, this pane also waits for that bridge to connect, up to the prerequisite's `readyTimeout`. Unknown names and cycles are errors. |
| `readyTimeout` | integer ≥ 1 | `45` | Seconds dependents wait for this pane's bridge. |
| `autoStart` | boolean | `true` | Start when TermGrid starts. Elevated panes never auto-start. |
| `verbosity` | `minimal` / `concise` / `verbose` | `concise` in `ai_wrapper` | Controls ACP tool display. Minimal hides tool messages. Concise shows titles, collapses available output and exposes failed calls. Verbose shows each available update. Agent replies and approval prompts remain visible in all modes. |
| `ptyBridge` | boolean | `false` | Attach the PTY bridge and screen model (used by agent wrappers for readiness and screen parsing). |
| `kind` | `"shell"` \| `"pane"` | `"shell"` if `role` is `"shell"`, else `"pane"` | Shells get the terminal badge and appear in shell choices. |
| `role` | string (free text) | `"shell"` for kind `shell`, else `"custom"` | Shell-only features (`startupCommand`, `elevated`, shell configuration) require role `"shell"`. |
| `shellType` | string; `"cmd"` \| `"powershell"` are recognized | — | Used by `startupCommand` and elevated mode. |
| `startupCommand` | string (may be empty or multi-line) | — | Run when a shell starts. TermGrid passes the decoded text unchanged to cmd via `TERMGRID_CMD_RAW` or to PowerShell as `-Command <text>`. |
| `elevated` | boolean | `false` | Run as administrator. Only for role `"shell"` with `shellType` `"cmd"` or `"powershell"`, not `other`, not `configuredShell`. |
| `configurable` | boolean | `false` | Offer this shell in the shell-configuration dialog. |
| `other` | boolean | `false` | Marks the "Other" card: start a custom command. |
| `configuredShell` | boolean | `false` | Written by the editor for panes created through the shell-configuration dialog. Rarely set by hand. |
| `label` | string | template name | Label in the picker. |
| `icon` | string | — | Built-in glyph name; `"terminal"` and `"custom"` are the useful ones. Other values (e.g. `"claude"`, `"codex"`) are fine; the badge then decides the glyph. |
| `badge` | object | shell: dark terminal badge | Colored badge in the picker and pane header; see below. |

**`badge` object**

| Field | Description |
|---|---|
| `colors` | **Required.** 1–2 `"#RRGGBB"` strings. Two colors make a diagonal gradient. |
| `iconFile` | `"assets/badges/<name>.svg"`, a file under `static/assets/badges`. |
| `fillPath` / `strokePath` | Inline SVG path data (24×24 viewBox). |

Use exactly one approach: `iconFile`, or `fillPath` and/or `strokePath`.

```jsonc
"badge": { "colors": ["#4285f4", "#00bfa5"], "iconFile": "assets/badges/antigravity.svg" }
```

## 8. Variables and `${...}` substitution

| Variable | Meaning |
|---|---|
| `${APP}` | Application root folder. |
| `${name}` | The final pane name. Available only in the pane's recipe and overrides, including its instruction mapping. |
| `${scratch}` | The pane's scratch folder, `<APP>/../Temp/Scratch/<name>`. Available wherever `${name}` is, and in instruction masters. |
| `${job_title}` | The optional pane title in the same recipe fields as `${name}`. An explicit title takes precedence in its pane. Without one, normal catalog and environment lookup applies. |
| `${MYVAR}` | A catalog `variables` entry. |
| `${COMSPEC}`, `${USERPROFILE}`, `${LOCALAPPDATA}`, … | Any environment variable (case-insensitive on Windows). |

TermGrid expands JSONC string values, including array entries and nested settings. Object keys, numbers, booleans and null keep their original types and values. The layout's `template_file` selector can use `${APP}` and environment variables because it resolves before the catalog is loaded. Elsewhere, built-ins take precedence over declared catalog variables, which take precedence over the process environment. Catalog variables can refer to other declared variables. Pane and group names resolve before `${name}` becomes available.

Each argument stays one argument, even when a substitution contains spaces. Expansion never invokes a shell or recursively interprets text inserted from the environment or a pane name. `$name` stays literal. Write `$${variable}` to pass a literal `${variable}` to a shell or tool. Unknown references, cycles and malformed placeholders report their source location. Saving through the editor preserves unchanged expressions.

The profile's `startup_cmd` uses global scope for each argument and launches the validated executable directly. The pane's `startupCommand` goes to its shell unchanged. Within `startupCommand`, use the shell's own variable and escaping syntax, including PowerShell expressions such as `${env:PATH}`.

```jsonc
"variables": { "TOOLS": "${APP}/../tools", "PY": "${TOOLS}/.venv/Scripts/python.exe" }
```

### Variable scopes and layout-level variables

Variables resolve in four scopes in strict load order:

| Phase / Scope | Applies to | Available variables (highest → lowest) | Notes |
| --- | --- | --- | --- |
| **1. Layout selector** | Layout's `config_file` / `template_file` | `${APP}` → layout variables → OS env | Runs before the catalog is loaded, so catalog `variables` are not available. |
| **2. Catalog scope** | Catalog's `variables`, `services`, `template_types`, `pane_templates` | `${APP}` → catalog `variables` → OS env *(+ deferred `${name}`, `${job_title}`)* | Cannot see layout-level variables. |
| **3. Merged layout scope** | `profile`, `port`, `startup_cmd`, `workspaces`, `settings`, layout overrides | `${APP}` → `catalog.variables` / layout variables → OS env | A layout variable cannot share a name with a catalog variable. |
| **4. Per-pane scope** | Resolved recipe fields, `instructions`, layout-side pane overrides | `${name}`, `${job_title}` → `${APP}` → catalog / merged → OS env | Pane/group `name` and `names` resolve before `${name}` is bound. |

In a layout file, any top-level string key outside the built-in layout fields is accepted as a **layout variable** if its name matches `[A-Za-z_][A-Za-z0-9_]*` (excluding `APP`, `name`, `job_title`), its value is a non-empty string without control characters, it is actually referenced via `${key}` in the layout, and it does not collide with a catalog variable. When running `startup_cmd`, TermGrid also exports `TERMGRID_INSTANCE_CONFIG` with the absolute path to the selected layout JSONC file.

### Names in generated instructions

A shared pane recipe can set `"instructions": { "master": "${job_title}.md", "destination": "AGENTS.md" }`. The pane title selects the master. Launcher arguments such as `--role Worker` continue to determine aiChat permissions.

In instruction masters and shared `rules.md`, `${name}` inserts the destination pane's current name. `${scratch}` inserts that pane's scratch folder. `${job_title.Tech}` inserts the current name of the unique pane declaring `job_title: "Tech"`, or a legacy pane using the literal master `Tech.md`. References are case-sensitive. Use `${job_title.Worker1}` through `${job_title.Worker8}` to refer to workers by their stable pane IDs after a rename or when workers share one master.

The instructions check and sync report unknown or ambiguous job titles with the Markdown source line and column before writing. Substitution runs once and leaves source files and escaped, unrelated, or malformed expressions unchanged, even when an expression contains another token.

## 9. Services (readiness checks)

A service is an HTTP readiness check defined in a catalog's `services`. Panes listing it in `requiresServices` wait until it succeeds; on timeout the pane is marked failed with an explanation. Service names: 1–48 of `[A-Za-z0-9_-]`.

| Field | Type | Description |
|---|---|---|
| `check.type` | `"httpJson"` | The only value. |
| `check.url` | string | `http://` with a **numeric** loopback host (`127.0.0.1`, `[::1]`), optional port and query; no credentials or `#fragment`. `${VAR}` allowed. |
| `check.expect` | non-empty object | Success = HTTP 200 and each key in `expect` equals the same key in the JSON response (other keys are ignored). |
| `timeoutSeconds` | number > 0, **required** | Total time to keep checking. |
| `intervalSeconds` | number > 0, **required** | Delay between attempts. |

```jsonc
{
  "variables": { "AICHAT_PORT": "9830" },
  "services": {
    "aichat": {
      "check": {
        "type": "httpJson",
        "url": "http://127.0.0.1:${AICHAT_PORT}/api/ready",
        "expect": { "service": "aichat", "ready": true }
      },
      "timeoutSeconds": 30,
      "intervalSeconds": 0.5
    }
  },
  "template_types": { "wrapper": { "requiresServices": ["aichat"] } }
}
```

## 10. Workspace grid layout

The grid is 12 columns wide. Each rectangle uses integers with `x >= 0`, `y >= 0`, `w >= 1`, `h >= 1`, and `x + w <= 12`. Rows are unbounded. Keys are pane **IDs**, not names.

Without `layout`, panes are auto-tiled: 1–3 panes in one row; 4 → 2×2; 5–6 → 3 columns; 7+ → 4 columns; the last row stretches to fill.

```jsonc
{
  "workspace": "Leaders",
  "panes": [{ "template": "claude", "name": "Claude" }, { "template": "codex-leader", "name": "Prime" }],
  "layout": {
    "Claude": { "x": 0, "y": 0, "w": 6, "h": 12 },
    "Prime":  { "x": 6, "y": 0, "w": 6, "h": 12 }
  },
  "maximized": null
}
```

## 11. IDs, names and limits

- ID syntax: 1–48 characters of `[A-Za-z0-9_-]`.
- **Pane ID:** explicit `id`, else the name itself if it is valid ID syntax, else `pane-<uuid5 hex of name>`. `"Claude"` → `Claude`; `"My Pane"` → `pane-…`.
- **Workspace ID:** explicit `id`, else always `workspace-<uuid5 hex of name>` (e.g. `workspace-2f963b14f1db5f1498431471ee5482bd`).
- Pane names and IDs are unique across the whole layout (case-insensitive); workspace names and IDs likewise.
- Pane names must be non-empty with no control characters.
- At most **32 panes** per layout.
- Renaming a pane changes its derived ID; the editor writes an explicit `id` to keep the running terminal and its grid position.

## 12. How a pane is resolved (worked example)

A sample pane entry in a personal layout that selects its own catalog:

```jsonc
{ "template": "codex-worker", "readyAfter": ["Prime"], "id": "Worker1", "name": "c1" }
```

1. `config/layouts/my-profile.jsonc` selects the operator-supplied `config/my-templates.jsonc` via `"template_file": "../my-templates.jsonc"`.
2. `pane_templates["codex-worker"]` inherits `codex_wrapper` → `ai_wrapper`.
3. Merge: `ai_wrapper | codex_wrapper | codex-worker | { "readyAfter": ["Prime"] }`.
4. Substitute: `${CHATROOM_DIR}` = `<APP>/../aiChat`, `${name}` = `c1`.
5. Check that the `requires` files exist, find `executable`, check `cwd`.
6. Result (simplified):

   ```jsonc
   {
     "id": "Worker1", "title": "c1", "kind": "pane", "role": "custom",
     "autoStart": true, "ptyBridge": true, "readyAfter": ["Prime"],
     "command": [".../aiChat/.venv/Scripts/python.exe",
                 ".../aiChat/scripts/wrapper.py", "codex", "--name", "c1", "--role", "Worker", "..."]
   }
   ```

7. Settings: `config/default.template.jsonc` settings, overridden by the layout's settings.

## 13. Selecting and validating a layout

Start with no argument to use `config/layouts/default.local.jsonc` when it exists, or the empty shipped `config/default.jsonc` on first run. If an older copy of the shipped layout remains at `config/layouts/default.jsonc`, the new shipped path takes precedence. You can still select the older copy by passing its path to `--config`. To create a personal default, save your own layout at `config/layouts/default.local.jsonc`. TermGrid validates that file on startup. Browser edits leave layout files unchanged.

When only `TERMGRID_PROFILE` is set to a non-default name, TermGrid selects `config/layouts/<name>.jsonc`. An explicit `--config` chooses that layout directly. Relative command-line paths are based on the caller's working directory. Use `--config config/default.jsonc` from the application folder to select the shipped layout. Supply the same explicit argument to stop or restart an instance.

```powershell
.\start.bat --config .\config\example.config.jsonc
python -m backend.launch_entry --config config/example.config.jsonc --validate
```

The example uses the built-in shell catalog. It opens a workspace with a Command Prompt pane that starts on demand. Validation checks the layout and its catalog before startup.

**Minimal layout using the built-in templates from `config/default.template.jsonc`:**

```jsonc
{
  "profile": "mine",
  "workspaces": [ { "workspace": "Main", "panes": ["cmd", "powershell"] } ]
}
```

**Minimal layout with its own catalog** (no merge with `config/default.template.jsonc` unless the catalog uses `extends`):

```jsonc
// mine.jsonc
{
  "template_file": "./config/mine.jsonc",
  "workspaces": [ { "workspace": "Main", "panes": [ { "template": "py", "names": ["a", "b"] } ] } ]
}
```

```jsonc
// config/mine.jsonc
{
  "pane_templates": {
    "py": {
      "label": "Python",
      "executable": { "findOnPath": ["python.exe"] },
      "args": ["-i"],
      "cwd": "${APP}"
    }
  }
}
```
