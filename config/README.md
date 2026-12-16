# TermGrid `config/` Guide (JSONC Reference)

Complete reference for TermGrid's JSONC configuration system: every supported feature, how config files chain and include one another, how variables work across files, and every acceptable variable.

**Sources of truth:** [backend/layout_config.py](../backend/layout_config.py), [backend/config_expansion.py](../backend/config_expansion.py), [backend/config_defaults.py](../backend/config_defaults.py), [backend/jsonc.py](../backend/jsonc.py), [backend/pane_instructions.py](../backend/pane_instructions.py), and [docs/readme-config.md](../docs/readme-config.md).

---

## Contents

1. [JSONC Syntax & Patching](#1-jsonc-syntax--patching)
2. [File Roles & Chaining / Including Config Files](#2-file-roles--chaining--including-config-files)
3. [How Variables Work Across JSONC Files](#3-how-variables-work-across-jsonc-files)
4. [Complete Reference of All Acceptable Variables](#4-complete-reference-of-all-acceptable-variables)
5. [Layout File Reference (`start.jsonc` / `default.jsonc`)](#5-layout-file-reference)
6. [Shared Defaults Reference (`config/default.template.jsonc`)](#6-shared-defaults-reference)
7. [Template Catalog Reference (`config.jsonc`)](#7-template-catalog-reference)
8. [Pane Recipe Fields (All 24 Fields)](#8-pane-recipe-fields)
9. [Services (HTTP Readiness Checks)](#9-services-http-readiness-checks)
10. [Workspaces, Grid Layout & Limits](#10-workspaces-grid-layout--limits)
11. [Instruction Sync, `startup_cmd` & `rules.txt`](#11-instruction-sync-startup_cmd--rulestxt)
12. [Validation & Troubleshooting Commands](#12-validation--troubleshooting-commands)

---

## 1. JSONC Syntax & Patching

- **Encoding:** UTF-8 (optional UTF-8 BOM supported).
- **Comments:** `//` line comments and `/* ... */` block comments are allowed anywhere trivia is valid.
- **Trailing commas:** Allowed in both objects (`{ ... , }`) and arrays (`[ ... , ]`).
- **Strict JSON values:** `NaN`, `Infinity`, and `-Infinity` are rejected. Duplicate property names in the same object are errors.
- **Strict schema:** Unknown fields fail fast with `<file>:<line>:<column>: unknown field '<name>'` (except referenced top-level layout variables; see [Section 3](#3-how-variables-work-across-jsonc-files)).
- **Comment-preserving saves:** When the browser UI saves edits (`saveLayoutOnEdit: true`), `backend/jsonc.py` patches only changed tokens in place, preserving your comments, formatting, and unchanged `${...}` expressions.

---

## 2. File Roles & Chaining / Including Config Files

TermGrid uses **three** kinds of JSONC file:

| Role | Typical Path | Loaded When | Purpose |
|---|---|---|---|
| **Shared defaults** | `config/default.template.jsonc` | **Always** | Supplies `min_port` / `max_port`, default `settings`, and stock shell templates (`cmd`, `powershell`, `other`, `command_shell`). |
| **Layout file** | `config/default.jsonc`, `config/example.config.jsonc`, or a profile layout like `config/<profile>/start.jsonc` | Selected via `--config <path>` (or `config/layouts/default.local.jsonc` / `config/default.jsonc` if omitted) | Declares `profile`, `workspaces`, `panes`, optional `startup_cmd`, `settings` overrides, and optionally selects one template catalog. |
| **Template catalog** | `config/<profile>/config.jsonc` (or `config/default.template.jsonc` by default) | Selected by the layout's `config_file` or `template_file` | Defines reusable `variables`, `template_types`, `pane_templates`, and `services`. |

### How file chaining works

```
Layout file (e.g. config/3-AI/start.jsonc)
  ├── always reads shared defaults ──────────────▶ config/default.template.jsonc
  │     (min_port, max_port, default settings)          ▲
  │                                                     │ optional `extends`
  └── selects ONE catalog via `config_file`             │ (imports stock entries
      or `template_file` ────────────────────────▶ Template catalog (e.g. config/3-AI/config.jsonc)
                                                        ├── `variables` (chained via ${VAR})
                                                        ├── `template_types` (chained via `template_type`)
                                                        ├── `pane_templates` (inherit `template_type`)
                                                        └── `services`
```

### Exact include / chaining rules

1. **Layout → Catalog (`config_file` or `template_file`):**
   - Set `"config_file": "./config.jsonc"` or `"template_file": "./config.jsonc"` in the layout file.
   - `config_file` and `template_file` are aliases; **setting both is an error**.
   - If you omit both, `config/default.template.jsonc` serves as the catalog directly.
   - If you select a custom catalog, stock templates (`cmd`, `powershell`, `other`) are **not** included automatically — import only what you want with `extends`.
   - The selector path resolves relative to the **layout file's directory** (or can be an absolute/variable-expanded path such as `"${config_dir}/config.jsonc"`).

2. **Catalog → Shared Defaults (`extends`):**
   - A selected catalog can include stock entries from `config/default.template.jsonc` using top-level `"extends"`:
     ```jsonc
     {
       "extends": {
         "pane_templates": ["powershell", "cmd", "other"]
       }
     }
     ```
   - Allowed `extends` sections: `variables`, `template_types`, `pane_templates`, `services`.
   - **Array form** (all 4 sections): imports the named stock entries unchanged (names must be unique and exist in `config/default.template.jsonc`).
   - **Object override form** (`pane_templates` and `template_types` only): maps each stock name to a shallow override object of recipe fields (all recipe fields allowed **except** `template_type`; `{}` inherits unchanged):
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
   - **Automatic transitive imports:** Selecting a stock entry automatically pulls in any `template_type` chain it references (e.g., `cmd` pulls in `command_shell`) and any stock `variables` referenced by selected/imported entries or services. Imported `template_types` do not appear in the UI pane picker.
   - **Local precedence & conflict rule:** A local entry with the same name replaces an array selection or imported dependency as a whole. A name overridden via the `{ name: { ... } }` object form **cannot** also be defined locally.
   - **No multi-hop file-to-file catalog chaining:** `extends` **only** reads from `config/default.template.jsonc`, and `config/default.template.jsonc` forbids `extends`. You cannot chain `catalog-a.jsonc → catalog-b.jsonc → default.template.jsonc` across separate files.

3. **In-file template inheritance (`template_type`):**
   - Within a catalog, `template_types` can inherit from other `template_types` to arbitrary depth (`ai_wrapper` → `codex_wrapper` → `codex-worker`). Circular chains are rejected.
   - Merges are **shallow** (each child field replaces the parent field completely; arrays like `args` and objects like `env` are replaced, not concatenated; use `argsAppend` to add entries after the inherited `args`):
     ```
     effective pane = template_type chain (outermost first) | pane_template | layout pane-entry overrides
     ```

4. **Settings merge:**
   - Shallow merge: `config/default.template.jsonc` `settings` | layout `settings`.
   - `saveLayoutOnEdit` defaults to `true` if omitted from both.
   - `version`, `workspaces`, and `activeWorkspaceId` are derived and rejected if written inside `settings`.

5. **Relative path base rules:**
   - `config_file` / `template_file` → relative to the **layout file's directory**.
   - Recipe paths (`cwd`, `requires`, `pathPrepend`, relative `executable`) → relative to the **catalog file's directory** (even when overridden in the layout!).
   - `startup_cmd[0]` → relative to **`${APP}`** (the TermGrid application folder, which is also `startup_cmd`'s working directory).
   - Omitted `cwd` → defaults to the **parent** of `${APP}`.

---

## 3. How Variables Work Across JSONC Files

TermGrid expands `${VAR}` placeholders in JSONC **string values** (including array items and nested objects). Object keys, numbers, booleans, and `null` are never expanded.

### Scoping across files (critical rules)

Variables resolve in **four distinct scopes** in strict load order:

| Phase / Scope | Where It Applies | Available Variables (Highest → Lowest Precedence) | Notes |
|---|---|---|---|
| **1. Layout selector** | Layout's `config_file` / `template_file` | `${APP}` → layout variables → OS env | Runs **before** the catalog is loaded, so catalog `variables` are not available here. |
| **2. Catalog scope** | Catalog's `variables`, `services`, `template_types`, `pane_templates` | `${APP}` → catalog `variables` → OS env *(+ `${name}`, `${job_title}` deferred for recipes)* | **Cannot see layout-level variables.** Catalog values are resolved independently of the layout. |
| **3. Merged layout scope** | Layout's `profile`, `port`, `startup_cmd`, `workspaces` (names/IDs/layout options), `settings`, and layout-side pane overrides | `${APP}` → `catalog.variables \| layout variables` → OS env | A layout variable **cannot** share a name with a catalog variable (raises `layout variable 'X' also exists in the selected catalog`). |
| **4. Per-pane scope** | A pane's resolved recipe fields, `instructions`, and layout-side overrides | `${name}`, `${job_title}` → `${APP}` → catalog (for recipe fields) or merged (for layout overrides) → OS env | Pane/group `name`/`names` resolve **before** `${name}` is bound. |

### Layout-level variables (e.g. `config_dir`)

In a **layout file**, any top-level string key outside the built-in layout fields (`profile`, `port`, `config_file`, `template_file`, `keep_running_without_browser`, `startup_cmd`, `workspaces`, `activeWorkspace`, `settings`) is accepted as a **layout variable** if and only if:
- Its name matches `[A-Za-z_][A-Za-z0-9_]*` and is not reserved (`APP`, `name`, `job_title`).
- Its value is a non-empty string without control characters.
- It is **actually referenced** via `${key}` somewhere in the layout (directly or transitively through another layout variable). Unreferenced top-level keys are rejected as `unknown field`.
- It does not collide with a variable name in the selected catalog.

Example (`config/3-AI/start.jsonc`):
```jsonc
{
  "profile": "3-AI",
  "config_dir": "${APP}/config/3-AI",
  "config_file": "${config_dir}/config.jsonc",
  "startup_cmd": ["./data/.venv/Scripts/python.exe", "${config_dir}/sync_instructions.py"]
}
```
Layout variables are immutable during browser runtime edits (TermGrid preserves them unchanged when saving layout edits).

### Expansion & escaping mechanics

- **Single-pass only:** Inserted values (from env vars, `${name}`, etc.) are **never** re-scanned for `${...}` tokens.
- **No shell invocation:** Each `args` element remains a single argv entry even when expanded values contain spaces or punctuation.
- **Escaping:** Write `$${VAR}` to emit a literal `${VAR}`. Bare `$VAR` (without braces) is always literal.
- **Literal (non-expanded) fields:**
  - `startupCommand` is passed verbatim to the shell (use the shell's own syntax, e.g., `${env:PATH}` in PowerShell).
  - `job_title` on a pane entry is read literally (must be a safe role stem).
- **Cycles & errors:** Circular variable references (`A → B → A`), unknown variables, empty `${}`, nested `${...{...}}`, and control characters inside `${...}` fail fast with file, line, and column.

---

## 4. Complete Reference of All Acceptable Variables

### 4.1 Built-in JSONC variables

| Variable | Value | Allowed In | Reserved? |
|---|---|---|---|
| `${APP}` | Absolute path to the TermGrid application root folder (where `start.bat` lives). | Everywhere strings are expanded (layout, catalog, defaults, `startup_cmd`, recipes, `services`). | Yes — cannot be declared in `variables` or layout variables. |
| `${name}` | Final display name of the pane (or each item in `names` for a group). | Pane recipes (`template_types`, `pane_templates`), `instructions`, and layout-side pane overrides. **Not** available at top level or in `variables` / `services`. | Yes — cannot be declared in `variables` or layout variables. |
| `${scratch}` | The pane's shared scratch folder, `<APP>/../Temp/Scratch/<name>`. | Same places as `${name}`, and in instruction masters and `rules.md`, where it renders as `Temp\Scratch\<name>` for the pane (`YOURNAME` in the shared role copies). | Yes — cannot be declared in `variables` or layout variables. |
| `${job_title}` | Optional `job_title` declared on the pane entry (e.g., `Orchestrator`, `Builder`). | Pane recipes, `instructions`, and layout-side pane overrides. If a pane sets `job_title`, it takes precedence; if omitted, falls back to catalog `variables` / OS env, or errors if unresolved. | Reserved as a layout variable name; usable as a pane property. |

### 4.2 User-defined JSONC variables

| Kind | Where Declared | Naming Rules | Allowed Value |
|---|---|---|---|
| **Catalog variables** | `"variables": { "KEY": "value" }` in `config/default.template.jsonc` or the selected catalog | `[A-Za-z_][A-Za-z0-9_]*`; cannot be `APP` or `name`. | Non-empty string without control characters. May reference `${APP}`, other catalog variables, and OS env vars. |
| **Layout variables** | Top-level `"KEY": "value"` in a layout file (e.g., `"config_dir": "${APP}/config/3-AI"`) | `[A-Za-z_][A-Za-z0-9_]*`; cannot be `APP`, `name`, or `job_title`; must be referenced in the layout; cannot duplicate a catalog variable name. | Non-empty string without control characters. May reference `${APP}`, other layout variables, and OS env vars (and catalog variables when used after catalog load). |

### 4.3 OS / Process environment variables

- Any variable present in the TermGrid process environment can be referenced as `${ENV_VAR}`.
- **Windows:** Lookup is **case-insensitive** (`${comspec}` and `${COMSPEC}` both resolve).
- **Commonly used examples:** `${COMSPEC}`, `${USERPROFILE}`, `${LOCALAPPDATA}`, `${APPDATA}`, `${PATH}`, `${SystemRoot}`.
- **Precedence:** Built-ins (`${APP}`, `${name}`, `${job_title}`) > declared catalog/layout variables > OS environment variables.
- **Privacy in errors:** Values expanded from the OS environment are redacted as `(expanded environment value)` in validation error messages.

### 4.4 Runtime environment variable exported to `startup_cmd`

| Environment Variable | Set By | Value |
|---|---|---|
| `TERMGRID_INSTANCE_CONFIG` | TermGrid launcher/service when running `startup_cmd` | Absolute path to the selected layout JSONC file. |

### 4.5 Variables in generated instruction Markdown files (`*.md` and `rules.md`)

When `backend/pane_instructions.py` (or a profile's `sync_instructions.py`) generates `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` from role masters and `rules.md`, it performs a separate single-pass substitution:

| Token | Value | Notes |
|---|---|---|
| `${name}` | Destination pane's current display name. | Case-sensitive. |
| `${job_title.<Role>}` | Current display name of the unique pane declaring `"job_title": "<Role>"` (or legacy literal master `<Role>.md`). | Case-sensitive (`<Role>` matches `[A-Za-z][A-Za-z0-9_-]*`). Fails with line/column if unknown or ambiguous (multiple panes share that `job_title`). |
| `${job_title.Worker1}` … `${job_title.Worker8}` | Current display name of the pane whose stable `id` is `Worker1` … `Worker8` (matched case-insensitively). | Lets shared-role workers (e.g., multiple `Builder` panes) be referenced unambiguously even after renames. |

Escaped tokens (`$${...}`), unrelated tokens, and malformed/unclosed fragments are left untouched in Markdown masters.

---

## 5. Layout File Reference

Allowed top-level fields in a layout file (plus any referenced [layout variables](#layout-level-variables-eg-config_dir)):

| Field | Type | Default | Description |
|---|---|---|---|
| `profile` | string | layout filename stem | Profile ID (`[A-Za-z0-9_-]{1,48}`, no Windows reserved names). Determines `<APP>/data/<profile>` and instance identity. |
| `port` | integer `1..65535` | auto from `min_port..max_port` | Fixed HTTP port tried on its own. |
| `config_file` / `template_file` | string | `config/default.template.jsonc` | Path (relative to layout dir) of the template catalog. Use at most one. |
| `keep_running_without_browser` | boolean | `false` | Keep the TermGrid server running after the last browser tab closes. |
| `startup_cmd` | nonempty `string[]` | omitted | Executable + arguments run once (hidden, up to 30 s) before a new instance starts panes. |
| `workspaces` | array (**required**) | — | At least one workspace object. |
| `activeWorkspace` | string | first workspace's ID | Workspace **ID** shown initially. |
| `settings` | object | `{}` | Shallow overrides of `config/default.template.jsonc` `settings`. |

### Settings keys (`settings` object)

| Key | Allowed Values | Default |
|---|---|---|
| `theme` | `"system"` \| `"light"` \| `"dark"` | `"system"` |
| `fontSize` | integer `10..32` | `14` |
| `fontFamily` | `"Consolas"` \| `"Cascadia Mono"` \| `"JetBrains Mono"` \| `"Fira Code"` \| `"monospace"` | `"Consolas"` |
| `terminalPalette` | `"dark-slate"` \| `"match-app"` \| `"high-contrast"` \| `"light"` | `"dark-slate"` |
| `cursorStyle` | `"block"` \| `"bar"` \| `"underline"` | `"block"` |
| `cursorBlink` | boolean | `true` |
| `multilinePasteGuard` | boolean | `false` |
| `rightClick` | `"menu"` \| `"paste"` | `"menu"` |
| `attentionAlert` | `"mute"` \| `"visual"` \| `"bell"` | `"mute"` |
| `scrollback` | integer `100..100000` | `5000` |
| `confirmExit` | boolean | `true` |
| `copyOnSelection` | boolean | `false` |
| `saveLayoutOnEdit` | boolean | `true` |

---

## 6. Shared Defaults Reference

`config/default.template.jsonc` is always loaded. Allowed top-level fields:

- `min_port`, `max_port` (**required**, integers `1024..65535`, `min_port <= max_port`)
- `settings` (**required**, object)
- `variables`, `template_types`, `pane_templates`, `services` (optional; used directly when a layout has no `config_file`/`template_file`, and as the stock source for `extends`)
- `extends` is **forbidden** in `config/default.template.jsonc`.

---

## 7. Template Catalog Reference

Allowed top-level fields in a selected catalog (`config_file` / `template_file`):

- `extends` — optional stock selector from `config/default.template.jsonc` (`variables`, `template_types`, `pane_templates`, `services`).
- `variables` — `{ "NAME": "string" }`.
- `template_types` — `{ "type_name": { ...partial recipe... } }`. May inherit another type via `template_type`. Not shown in the UI picker.
- `pane_templates` — `{ "template_name": { ...recipe... } }`. Required unless `extends` is present. Every final pane template must resolve an `executable`. Shown in the Add Pane picker (local templates first, then `extends` templates).
- `services` — `{ "service_name": { ... } }`.
- `settings`, `min_port`, and `max_port` are **not** allowed in a catalog.

---

## 8. Pane Recipe Fields

Valid in `template_types`, `pane_templates`, and as per-pane overrides on a layout pane entry (`template_type` is catalog-only; `paneWorkspace` and `instructions` are catalog-recipe-only and cannot be overridden in a layout):

| Field | Type | Default | Description |
|---|---|---|---|
| `executable` | `string` \| `{ "findOnPath": string[] }` | **required** | Absolute path, path relative to catalog dir, or bare executable name searched across `pathPrepend` + `env.PATH` (or process `PATH`). `findOnPath` uses the first match. |
| `args` | `string[]` | `[]` | Command-line arguments (empty strings and multiline strings allowed). |
| `cwd` | `string` | parent of `${APP}` | Working directory; must exist (unless `paneWorkspace` + `startup_cmd` provisions it). |
| `paneWorkspace` | `boolean` | `false` | Catalog-only. Enforces `cwd` = `<parent of APP>/Temp/<name>` and scratch = `Temp/Scratch/<name>` (no symlinks/junctions/aliases; rejects reserved Windows names and `scratch`). |
| `env` | `{ [key: string]: string }` | `{}` | Extra environment variables passed to the pane process. |
| `pathPrepend` | `string[]` | `[]` | Directories prepended to `PATH` (also used to locate `executable`). |
| `requires` | `string[]` | `[]` | Paths that must exist at load time or validation fails. |
| `requiresServices` | `string[]` | `[]` | Service names from catalog `services` that must report ready before auto-start. |
| `readyAfter` | `string` \| `string[]` | — | Pane names or IDs that must start first (and connect `ptyBridge` if enabled, up to their `readyTimeout`). Cycles and unknown panes are errors. |
| `readyTimeout` | integer `>= 1` | `45` | Seconds dependents wait for this pane's `ptyBridge`. |
| `autoStart` | `boolean` | `true` | Start automatically when TermGrid starts (elevated panes never auto-start). |
| `ptyBridge` | `boolean` | `false` | Attach the PTY bridge and screen model for agent wrappers. |
| `kind` | `"shell"` \| `"pane"` | `"shell"` if `role == "shell"` else `"pane"` | Determines shell badge and shell picker eligibility. |
| `role` | `string` | `"shell"` or `"custom"` | Shell-only features (`startupCommand`, `elevated`, shell configuration) require `"shell"`. |
| `shellType` | `string` | — | `"cmd"` and `"powershell"` are recognized for `startupCommand` and `elevated`. |
| `startupCommand` | `string` | — | Literal shell source run on shell start (never `${...}`-expanded by TermGrid). |
| `elevated` | `boolean` | `false` | Run elevated (only `role: "shell"` with `shellType: "cmd" \| "powershell"`). |
| `configurable` | `boolean` | `false` | Offer this template in the shell-configuration dialog. |
| `other` | `boolean` | `false` | Marks the "Other" custom-command card. |
| `configuredShell` | `boolean` | `false` | Written by the browser editor for configured shell panes. |
| `label` | `string` | template name | Display label in the Add Pane picker. |
| `icon` | `string` | — | Built-in glyph name (`"terminal"`, `"custom"`, or custom name paired with `badge`). |
| `badge` | `{ colors, iconFile \| fillPath \| strokePath }` | shell badge | `colors`: 1–2 `"#RRGGBB"` hex colors. Use either `iconFile` (`"assets/badges/<name>.svg"` under `static/assets/badges`) **or** `fillPath`/`strokePath` (not both). |
| `instructions` | `{ master, destination }` | — | Catalog-only; requires `paneWorkspace: true`. `master`: role Markdown basename beside the catalog (e.g. `"${job_title}.md"`). `destination`: `"AGENTS.md"`, `"CLAUDE.md"`, or `"GEMINI.md"`. |

---

## 9. Services (HTTP Readiness Checks)

Defined in a catalog's `services` object (service names match `[A-Za-z0-9_-]{1,48}`):

```jsonc
"services": {
  "aichat": {
    "check": {
      "type": "httpJson",
      "url": "http://127.0.0.1:8300/api/ready",
      "expect": { "ready": true }
    },
    "timeoutSeconds": 30,
    "intervalSeconds": 0.5
  }
}
```

- `check.type`: must be `"httpJson"`.
- `check.url`: must use `http://` and a **numeric loopback** host (`127.0.0.1` or `[::1]`), valid non-zero port, no credentials, no `#fragment`. `${VAR}` expansion is supported.
- `check.expect`: non-empty JSON object; all listed keys must equal the response JSON's keys on HTTP 200.
- `timeoutSeconds`, `intervalSeconds`: finite positive numbers (`> 0`).

---

## 10. Workspaces, Grid Layout & Limits

### Workspace object fields

| Field | Type | Default | Description |
|---|---|---|---|
| `workspace` | `string` (**required**) | — | Unique tab title (case-insensitive). |
| `id` | `string` | `workspace-<uuid5>` | Explicit ID (`[A-Za-z0-9_-]{1,48}`). |
| `panes` | `array` (**required**) | — | Pane entries (may be empty). |
| `layout` | `object` | auto-tiled | Map of `paneId → { x, y, w, h }` (integers, `x >= 0`, `y >= 0`, `w >= 1`, `h >= 1`, `x + w <= 12`). Must list **every** pane ID in this workspace and nothing else. |
| `maximized` | `string \| null` | `null` | Pane ID shown maximized, or `null`. |
| `layoutStyle` | `"auto-retile"` \| `"columns"` \| `"rows"` | omitted | Optional workspace tiling mode. |
| `minColumnWidthPx` | integer `1..2^53-1` | omitted | Minimum column width in pixels. |
| `minRowHeightPx` | integer `1..2^53-1` | omitted | Minimum row height in pixels. |

### Pane entry forms (inside `workspaces[].panes`)

```jsonc
// 1. Bare string (template name == pane name)
"cmd"

// 2. Single pane object (supports optional id, job_title, and recipe overrides)
{ "template": "codex-worker", "id": "Worker1", "name": "a1", "job_title": "Builder" }

// 3. Group object (creates one pane per name; cannot set id)
{ "template": "claude", "names": ["Worker1", "Worker2"], "job_title": "Builder" }
```

### Naming & limits

- **Max panes per layout:** `32`.
- **ID syntax:** `[A-Za-z0-9_-]{1,48}`.
- **Derived pane ID:** `name` itself if valid ID syntax, else `pane-<uuid5>`.
- **Uniqueness:** Pane names/IDs and workspace names/IDs are unique (case-insensitive) across the entire layout.
- **`job_title` rules:** Must match `[A-Za-z][A-Za-z0-9_-]*`, cannot be `rules` (case-insensitive), cannot be a Windows reserved device name, and cannot be `Worker1`–`Worker8`.

---

## 11. Instruction Sync, `startup_cmd` & `rules.txt`

- **`startup_cmd`:** Runs hidden before a new profile instance binds/starts panes (skipped when reusing a running instance). Waits up to **30 seconds**; failure or timeout blocks startup fail-closed. Receives `TERMGRID_INSTANCE_CONFIG` set to the absolute layout path.
- **`rules.txt`:** Place `rules.txt` beside the selected layout file for the combined aiChat launcher to import on startup. The legacy `dchatroom_rules_file` layout field is rejected with a migration error.
- **Instruction sync:** Panes with `paneWorkspace: true` and `instructions` have their `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` generated from `<catalog_dir>/<master>` + `<catalog_dir>/rules.md` with a SHA-256 header stamp (`<!-- TermGrid instructions: master=<rev> sha256=<hash> -->`). Hand-edited files are backed up rather than overwritten.

---

## 12. Validation & Troubleshooting Commands

Run from the TermGrid application folder:

```powershell
# Validate a layout and its selected catalog without launching or running startup_cmd
python -B -m backend.launch_entry --config config/example.config.jsonc --validate

# Prepare paneWorkspace directories (Temp/<name> and Temp/Scratch/<name>)
python -B -m backend.launch_entry --config config/3-AI/start.jsonc --prepare-workspaces

# Check which rules.txt the combined launcher will pick up for a layout
python -B -m backend.rules_file_lookup --config config/3-AI/start.jsonc
```
