# Team directory and activation

This guide describes what you can do today. See [how team switching works](architecture.md#switching-teams)
for the shutdown sequence and [the product vision](vision.md) for how a team
could coordinate work through aiChat in the future.

TermGrid uses one optional `config/teams.jsonc` per installation. The directory is self-contained. Opening an empty directory or validating a candidate creates no files. Existing layouts stay independent.

## Build a team

Open **Team Builder** and choose **New team** if the directory already contains teams. Choose a type, describe the purpose and set the team size.

**Choose AIs** lists detected CLIs and providers previously connected through ACP. All are checked initially. **Hire agents** and subsequent guided drafting show only the selected AIs. Use **Settings → AI providers** to set model and effort defaults for new agents. Existing assignments keep their settings.

The generated local catalog in `config/team-providers.jsonc` records available providers and model names. AI names are alphabetical. Model names with version numbers sort by descending version, then by date when present. Equal versions and unversioned names keep provider order. Agy offers Gemini models only. When a provider controls effort through its model or CLI, the separate effort control is disabled. Launch still requires the executable to be available.

## Edit a roster

1. Choose an AI, model and effort for each member. Choose **Default** to follow the CLI. Each agent can belong to only one saved team, even while on leave. Use a new name for each agent. Existing agents cannot transfer between teams. Removed names stay reserved. Use a single role stem such as `Reviewer` or `Team_Lead`.
2. Keep the team flat, choose a single leader or select **Custom**. Drag a member onto a manager or choose **Reports to**. The member’s direct reports move with them. Select two or more agents and drag one of them, press **G**, or choose **Group selected**. Give the group a name, then drag it onto another group or change **Reports to**. Click a group header and press **Delete** or **Backspace** to ungroup and move its members and reporting groups up one level. Drag an agent or group far sideways until the dashed outline appears to clear its manager and release its direct reports to you. Group members stay together. **Undo** restores the previous chart.
3. Choose a local agreement template and edit each member’s responsibilities. Expand the Markdown preview to review the content. **Approve & continue** requires no AI request.
4. Drag or select two terminals to swap them. Select one to set its workspace or grid coordinates. **Save team** writes the directory and a new profile under `../profiles/<team name> [<id>]/TermGrid/`. Saving works offline and leaves live workspaces alone.

To enter several members, paste one name per line or tab-separated spreadsheet rows into a blank Name field. The column order is Name, AI, Model, Effort and Job title. Leave empty cells for defaults. Duplicate copies the AI settings and job title to a new row with a blank name.

**Teams → Edit** opens the saved roster. Jump to a step, review your changes and save from Layout. Saved names are locked. Removing an agent reserves its name. To change a reporting line, use Reporting. A change to a running team takes effect on the next launch.

**Draft with AI** works on the selected section only. Review the provider, roster, reporting lines and guidance before sending. New teams use the selected template. For a saved team the prompt includes its saved agreement and the selected member’s saved instructions. Unsaved agreement and responsibility edits stay local. Choose an AI, model and effort for this request. Changing any selection requires another review. Sending runs the selected CLI in a temporary folder and leaves the agent’s launch settings unchanged. Review the proposed text and choose **Use suggestion** or **Discard**. Cancelling stops local generation. A submitted request may still consume quota. Navigation and saving never call an AI.

**Save draft** keeps one draft in the current browser origin. Reopen **Teams** on the same host, port and browser profile to resume. A draft does not reserve names.

**Launch without project** checks for required CLIs and wrapper files, then starts the selected TermGrid profile. The normal chat service prerequisites still apply. Launch uses the existing wrappers and does not start or configure aiChat. If another managed team is active, review the proposed switch first.

## Optional projects

After saving, choose **Open project** or use **Teams → Projects**. Enter the full local folder path. **New project** creates one folder under an existing parent after confirmation. **Open existing folder** links a directory in place. Multiple teams can link the same folder, and each team can have multiple links. The recent list shows other teams' projects in link order.

Choose **Review access** to see the project and the working folders of active members. **Launch with project** passes that one folder to Claude, Codex and Agy through `--add-dir` for this launch. Provider permissions still apply. Shells are unchanged. Plain launches and command-line starts omit the project. To change the selection, stop the team and launch again.

Links are saved in the optional `projects` list in `config/teams.jsonc`. **Locate** updates a missing path for all linked teams. **Unlink** removes only the selected team's link, leaving files and running sessions untouched. Drive roots, redirected paths and network shares are unsupported. A replaced folder requires a fresh access review.

## Changes to membership

Adding or retiring a member rebuilds the instructions for the whole team. Each file lists the current members, roles and reporting lines. The shared agreement and individual responsibilities carry forward. A new member gets a starting description based on their role and manager. Use **Draft with AI** for optional revisions, then review and approve them. No provider runs automatically.

Every generated document includes the current roster. Set `instructionSource` to `generated` to recalculate responsibilities after a change. Custom instructions keep their exact wording. TermGrid checks for local file edits before publishing changes.

## Stop, switch and manage availability

From **Teams**, choose **Stop team** on the running team or **Switch team** on an inactive team. TermGrid keeps the same window and port. Stopping returns to the empty default layout without restoring saved panes. Launching from a layout with terminals also requires reviewing those sessions.

Review the outgoing terminals and save unfinished work. Running sessions may be doing work even when no activity is visible. **Wait and recheck** refreshes the list. **Cancel** leaves sessions untouched. **Stop and switch** checks the target, closes every outgoing session and verifies that the service released ownership before starting the next team. A changed session or failed preflight invalidates the review. A failed shutdown blocks the incoming team. If the new launch fails after shutdown, reopen Teams to check the current state.

To change availability, stop the team first. In **Edit → Members**, choose **On leave** or **Active**, then go to **Layout → Save team**. Leave preserves the member's role, instructions, reporting lines and reserved seat. TermGrid omits that terminal and skips startup dependencies on it while the member is away. Returning restores eligibility at the next launch. Saving never launches a member. TermGrid also checks availability before starting matching named agent panes in standalone layouts. It leaves already-running standalone sessions and aiChat state alone.

## Retire an agent

Choose **Teams → Agents** to retire a member or release a removed agent's reserved name. Stop the team and any other matching sessions first. Review the direct reports who will report to you, then type the exact name. Retirement is permanent. TermGrid automatically renames the directory entry, saves its history and releases the original name. Every team needs at least one member. Retiring the last member archives the team with that agent’s history, including the agreement, layout and project links. The team name becomes available again. Project folders and other teams’ links stay intact. Members on leave still count.

Folder deletion is optional. Check the displayed paths before selecting it. Only working and scratch folders created and marked by TermGrid for this agent qualify. Existing unverified folders, redirected paths and Git worktrees are protected. Cleanup follows the archive save. A reused name gets separate folders even if cleanup fails or is skipped. Retirement updates generated handoffs and identifies custom sections that still mention the retiring agent. Review those sections before launching. aiChat permissions and chat history stay unchanged.

## Import a layout

Choose **Teams → Import layout** or **Import layout** on the first Members screen. The picker lists local `start.jsonc` files one folder below `config/` or `config/layouts/`. The adjacent `config.jsonc` must use supported stock wrappers and shell templates. The source files remain unchanged. Preview and save run offline.

1. Review the model, effort, titles, consoles, settings and dependencies. Codex leader and worker templates retain their stock launch flags, including `--approve-for-me`. The new team skips the old startup script. Scripts, instruction files and other custom files remain with the original layout.
2. Give each taken name a unique replacement. **Preview names** applies a prefix to the conflicting rows so you can review all proposed names before continuing. A new name gets a different agent workspace. Pane IDs and startup dependencies stay intact.
3. Continue through Members, Reporting, Instructions and Layout. Reporting begins flat. Choose managers explicitly and review fresh instructions. Save creates an independent managed copy. If the source, catalog or shared defaults changed during review, reopen Import layout.

Imported rosters keep their pane mappings and console positions. Add and Remove are unavailable on these teams. After saving, Edit lets you change AI settings, titles, reporting, instructions and agent positions. Ordinary layouts and teams created from scratch remain independent.

## Example

```jsonc
{
  "version": 1,
  "agents": {
    "Jim": { "ai": "codex", "status": "active" },
    "Susan": { "ai": "claude" },
    "Pat": { "ai": "agy", "status": "on_leave" }
  },
  "teams": {
    "Alpha": {
      "members": {
        "Jim": { "jobTitle": "Architect", "reportsTo": null }
      }
    },
    "Beta": {
      "agreement": "Review each change before handoff.",
      "order": ["Susan", "Pat"],
      "members": {
        "Susan": { "jobTitle": "Lead" },
        "Pat": { "jobTitle": "Designer", "reportsTo": "Susan" }
      }
    }
  }
}
```

Names match case-insensitively. Memberships use the directory spelling. Each agent has one provider and optional model and effort overrides. Omit the overrides for provider defaults. Employment defaults to active. Leave preserves memberships. Removing a membership preserves the directory entry. Ordinary directory saves cannot retire or restore agents.

A team may define up to 32 named groups in `groups`. For example, `"groups": {"Engineering": {}, "Quality": {"reportsTo": "Engineering"}}` lets members with `"reportsTo": "Quality"` share a reporting line to Engineering’s direct members. At launch, instructions skip members on leave and follow the next reporting level if no direct members are available. Groups have no seats or permissions.

Each team has 1–32 members. Additional shells count toward the layout’s 32-pane limit. Omit `reportsTo` or set it to null for a direct report to the human manager. The reporting graph must stay within the team and terminate at the human. Omit `order` for declaration order or supply every member exactly once. Agreement and instruction strings are plain text.

## Local API

Use the same origin and session token as other TermGrid edits. The request guard applies to all routes.

| Request | Body | Result |
|---|---|---|
| GET /api/teams | None | Directory, revision, activeTeam and recoveryRequired |
| POST /api/teams/validate | `{"directory": …}` | Current revision and affectedTeams without writing |
| PUT /api/teams | `{"directory": …, "revision": …}` | Saved revision and affectedTeams |
| GET /api/teams/providers | Optional `refresh=true` | CLI availability, ACP history, model catalog, effort choices and CLI defaults |
| GET /api/teams/layouts | None | Available import sources relative to config |
| POST /api/teams/import-preview | `{"source":"Trio/start.jsonc"}` | Verified team data, startup warning and source revision. Pass source and revision as `receipt` when creating the team. |
| POST /api/teams/preview | `{"directory": …, "name": …}` | Rendered Markdown, provider filenames and grid rectangles |
| POST /api/teams/create | `{"directory": …, "name": …, "revision": …}` | New profile path, members, affectedTeams and revision |
| POST /api/teams/edit | Same as create, then repeat with the returned summary as `confirm` | Review affected files, then save |
| POST /api/teams/draft-preview | AI, model, effort, section, roster, template and guidance | Reviewed AI settings and exact prompt |
| POST /api/teams/draft | Same as draft-preview plus the review result as `approved` | Suggested text only |
| POST /api/teams/retire | Name and revision, then repeat with `confirm`, `typedName` and optional `deleteFolders` | Review, then archive and report cleanup |
| GET /api/teams/projects?team=… | None | Linked teams and folder availability |
| POST /api/teams/projects | Team, revision, path and action (link, create, locate or unlink). Create requires `confirmCreate` matching the path. Locate requires `replacement`. | Save links and return the new revision |
| POST /api/teams/project-review | Team and linked path | Access review for the optional `project` field of transition |
| POST /api/teams/transition | Outgoing and incoming team names, optional project review. Use null for the standalone layout. Repeat with the returned review as `confirm`. | Review sessions, then queue disconnection. Reconnect after the session token changes. |

Pass the revision originally loaded for editing. Keep edits on a 409 conflict and reconcile them against a fresh GET. A 400 response identifies invalid input. An agent can appear in only one team. Transfers are rejected even after removal. Saves preserve comments on retained JSONC entries and leave unchanged bytes alone.

## Managed launch boundary

Managed launches use `../profiles/<team name> [<id>]/TermGrid/start.jsonc` with an ordinary TermGrid catalog. This convention keeps team metadata out of the launch schema. Saving a new team also creates its launch profile. Use Import layout for imported teams. The team name comes from the folder. The layout’s profile still selects its own TermGrid runtime directory.

The launcher, control CLI and service check the resolved active roster, job titles and stock wrapper arguments. Inactive members on leave have no launchable agent panes. While the team runs, stop it before removing one of its members or changing their employment status. Editing saved settings never restarts a process.

Each managed service locks its own profile before running startup hooks and releases it after verifying that its panes have exited. Team Builder can deploy different teams concurrently on separate ports. Switching teams inside a window still closes that window’s outgoing sessions. Standalone instruction sync cannot publish into managed workspaces through a managed profile. Standalone shell panes are independent of team availability.

If a service is interrupted or cannot verify shutdown, the profile marker `logs/runtime/.termgrid-active-<profileId>.json` remains. The API lists affected teams in `recoveryTeams` when a marker exists without its live lock. Other teams can still deploy. Directory edits remain blocked during recovery. Check the recorded team, its service and its terminal processes before clearing a stale marker. If any sessions are running or uncertain, leave the marker in place. The lock and marker contain runtime ownership only.

## Generated files and conflicts

The create route stages `config.jsonc`, `start.jsonc` and member Markdown together. The folder is published before the roster commit. A failed write rolls back the new folder. Retrying an interrupted save can reuse an identical folder. Conflicting files block the operation.

The launch profile uses stock wrapper types. The service checks the saved files and obtains exclusive ownership before copying approved instructions into the name-based workspaces. A generated file carries a content hash. An existing unrecognized or modified destination blocks publication before startup. Review the reported path and preserve local edits before retrying. The check-only CLI can inspect generated profiles without publishing them.

Directory saves update affected managed profiles under the same edit journal. If a save is interrupted, TermGrid checks the directory revision and file hashes before recovering the approved version.
