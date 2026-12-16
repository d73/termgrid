# Team directory and activation

TermGrid uses one optional `config/teams.jsonc` per installation. The directory is self-contained. Opening an empty directory or validating a candidate creates no files. Saving writes the directory only. Existing layouts stay independent.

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
      "order": ["Susan", "Jim", "Pat"],
      "members": {
        "Susan": { "jobTitle": "Lead" },
        "Jim": { "jobTitle": "Reviewer", "reportsTo": "Susan", "instructions": "Check regression coverage." },
        "Pat": { "jobTitle": "Designer", "reportsTo": "Susan" }
      }
    }
  }
}
```

Names match case-insensitively. Memberships use the directory spelling. Each agent has one provider and optional model and effort overrides. Omit the overrides for provider defaults. Employment defaults to active. Leave preserves memberships. Removing a membership preserves the directory entry. Ordinary directory saves cannot retire or restore agents.

Each team has 1–32 members. Additional shells count toward the layout’s 32-pane limit. Omit `reportsTo` or set it to null for a direct report to the human manager. The reporting graph must stay within the team and terminate at the human. Omit `order` for declaration order or supply every member exactly once. Agreement and instruction strings are plain text.

## Local API

Use the same origin and session token as other TermGrid edits. The request guard applies to all three routes.

| Request | Body | Result |
|---|---|---|
| GET /api/teams | None | Directory, revision, activeTeam and recoveryRequired |
| POST /api/teams/validate | `{"directory": …}` | Current revision and affectedTeams without writing |
| PUT /api/teams | `{"directory": …, "revision": …}` | Saved revision and affectedTeams |

Pass the revision originally loaded for editing. Keep edits on a 409 conflict and reconcile them against a fresh GET. A 400 response identifies invalid input. Global model changes affect every team containing that member. A title change affects only that team. Saves preserve comments on retained JSONC entries and leave unchanged bytes alone.

## Managed launch boundary

Managed launches use `config/teams/<team name>/start.jsonc` with an ordinary TermGrid catalog. This convention keeps team metadata out of the launch schema. The directory alone does not generate launch profiles. The team name comes from the folder. The layout’s profile still selects its own TermGrid runtime directory.

The launcher, control CLI and service check the resolved active roster, job titles and stock wrapper arguments. Inactive members on leave have no launchable agent panes. While the team runs, stop it before removing one of its members or changing their employment status. Editing saved settings never restarts a process.

The service holds the organization lock before running a startup hook until shutdown verifies that the tracked panes have exited. A competing launch is rejected, even for an unrelated roster. Stop the current team before starting another. Standalone instruction sync cannot publish into managed workspaces through a managed profile. Existing unmanaged layouts retain their launch behavior.

If a service is interrupted or cannot verify shutdown, the runtime marker `data/.termgrid-active-team.json` remains. The API returns `recoveryRequired` when the marker exists without the corresponding live lock. Check the recorded team, its service and its terminal processes before clearing a stale marker. If any sessions are running or uncertain, leave the marker in place. The lock and marker contain runtime ownership only.

The [interactive preview](../mockups/teams.html) uses in-memory sample data. Profile generation, provider discovery, approved instruction publication, automatic switching and retirement archival are separate from these backend operations.
