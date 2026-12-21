# Team directory and activation

This guide describes what you can do today. See [how team switching works](architecture.md#switching-teams)
for the shutdown sequence and [the product vision](vision.md) for how a team
could coordinate work through aiChat in the future.

TermGrid uses one optional `config/teams.jsonc` per installation. The directory is self-contained. Opening an empty directory or validating a candidate creates no files. Existing layouts stay independent.

## Prepare a team

Use standalone Team Builder to create, import, edit or retire teams.
To start a saved profile from this checkout, run
`start.bat --config "config/teams/Trio/start.jsonc"` with the desired team name.
TermGrid owns live sessions, project access and activation checks.

## Optional projects

Project links remain in the optional projects list in config/teams.jsonc.
Use the local API below to review access before switching. A project grant applies
only to the reviewed launch. Unlinking leaves files and running sessions intact.

## Stop, switch and manage availability

Save work before confirming a transition. The local transition API checks the
target and verifies shutdown before starting new sessions. Review again if any
session changes. If shutdown fails, check active sessions before retrying.
Use Team Builder to change availability while the team is stopped. Members on
leave keep their roles and seats and are omitted from the next launch.

## Local API

Use the same origin and session token as other TermGrid edits. The request guard applies to all routes.

| Request | Body | Result |
|---|---|---|
| GET /api/teams | None | Directory, revision, activeTeam and recoveryRequired |
| GET /api/teams/projects?team=… | None | Linked teams and folder availability |
| POST /api/teams/projects | Team, revision, path and action (link, create, locate or unlink). Create requires `confirmCreate` matching the path. Locate requires `replacement`. | Save links and return the new revision |
| POST /api/teams/project-review | Team and linked path | Access review for the optional `project` field of transition |
| POST /api/teams/transition | Outgoing and incoming team names, optional project review. Use null for the standalone layout. Repeat with the returned review as `confirm`. | Review sessions, then queue disconnection. Reconnect after the session token changes. |

Pass the revision originally loaded for editing. Keep edits on a 409 conflict and reconcile them against a fresh GET. A 400 response identifies invalid input. An agent can appear in only one team. Transfers are rejected even after removal. Saves preserve comments on retained JSONC entries and leave unchanged bytes alone.

## Managed launch boundary

Managed launches use `config/teams/<team name>/start.jsonc` with an ordinary TermGrid catalog. This convention keeps team metadata out of the launch schema. Saving a new team also creates its launch profile. Use Import layout for imported teams. The team name comes from the folder. The layout’s profile still selects its own TermGrid runtime directory.

The launcher, control CLI and service check the resolved active roster, job titles and stock wrapper arguments. Inactive members on leave have no launchable agent panes. While the team runs, stop it before removing one of its members or changing their employment status. Editing saved settings never restarts a process.

The service holds the organization lock before running a startup hook until shutdown verifies that the tracked panes have exited. A competing launch is rejected, even for an unrelated roster. Stop the current team before starting another. Standalone instruction sync cannot publish into managed workspaces through a managed profile. Standalone shell panes are independent of team availability.

If a service is interrupted or cannot verify shutdown, the runtime marker `data/.termgrid-active-team.json` remains. The API returns `recoveryRequired` when the marker exists without the corresponding live lock. Check the recorded team, its service and its terminal processes before clearing a stale marker. If any sessions are running or uncertain, leave the marker in place. The lock and marker contain runtime ownership only.

## Generated files and conflicts

The create route stages `config.jsonc`, `start.jsonc` and member Markdown together. The folder is published before the roster commit. A failed write rolls back the new folder. Retrying an interrupted save can reuse an identical folder. Conflicting files block the operation.

The launch profile uses stock wrapper types. The service checks the saved files and obtains exclusive ownership before copying approved instructions into the name-based workspaces. A generated file carries a content hash. An existing unrecognized or modified destination blocks publication before startup. Review the reported path and preserve local edits before retrying. The check-only CLI can inspect generated profiles without publishing them.

Directory saves update affected managed profiles under the same edit journal. If a save is interrupted, TermGrid checks the directory revision and file hashes before recovering the approved version.
