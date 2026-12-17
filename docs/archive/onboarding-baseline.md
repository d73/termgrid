# Team onboarding baseline

> **Archived point-in-time snapshot.** Recorded at `2d9ded0` (Phase 1 · 16 December 2026). For current user and API documentation, see the [Team directory guide](../team-directory.md).

The current loader can reproduce all three profile shapes. The first wizard needs separate handling for offline configuration, instruction publication and exclusive team activation. This baseline covers TermGrid through the command it builds for each wrapper. It does not test provider sessions or aiChat authorization, state changes or history.

## Offline fixtures

The paired `start.jsonc` and `config.jsonc` files under `tests/fixtures/onboarding/` retain the profile structure, settings, template inheritance, argument order and readiness dependencies. Leader names and model values are synthetic. The larger fixtures reference a nonexistent executable. No personal instructions, chat rules, startup scripts or session data are bundled.

| Profile | Workspaces and panes | Behavior to preserve |
|---|---|---|
| Trio | AI · 3 agents | Claude as Reviewer, Agy as Artist and Codex as Architect. All three override models. Codex specifies medium effort. |
| 4-Grandmasters | Consoles · 2, Leaders · 4, Workers · 8 | Codex leaders use medium effort. Workers wait for the fourth leader. |
| 5-Gods | Consoles · 2, Leaders · 5, Workers · 8 | Codex leaders use high effort. Workers wait for the fifth leader. |

Both larger profiles use pane IDs Worker1 through Worker8 for agents a1 through a8. Five Builders, two QA agents and one Support agent share the same worker recipe. Preserve IDs for geometry and dependencies. Neither a readiness dependency nor a workspace label establishes who reports to whom.

## What happens at launch

1. The combined launcher in `config/launch-termgrid-aichat.ahk` calls `backend/rules_file_lookup.py` and passes an optional adjacent `rules.txt` to the chat restart controller. This is separate from provider instruction rendering.
2. `backend/launch_entry.py` loads the layout. Instruction check and sync are explicit CLI modes. During ordinary startup, `backend/service.py` runs a configured `startup_cmd` and revalidates the layout before starting the service.
3. Trio has no startup command. Its local folder contains `Agent_Instructions/<title>.md` and `rules.txt`. No automatic publication from that folder was found in the TermGrid launch path. Existing workspace files cannot be assumed on a fresh install.
4. The two larger local profiles use identical standalone sync scripts. They combine `Templates/Leaders.md` or `Templates/Workers.md`, the title file and `Templates/Rules.md`. They produce per-agent files and shared exports in `Agent_Instructions/`. Import must never execute these scripts to discover a layout.
5. The built-in planner in `backend/pane_instructions.py` reads the master and `rules.md` beside the catalog. Tests reproduce the missing-master errors with Trio’s folder convention and verify a successful in-memory plan with catalog-adjacent sources. For managed profiles, stage approved member-specific sources per team. Check for external changes before publishing to the stopped agent’s workspace. The existing backup behavior alone does not provide user confirmation.

## Constraints for the first wizard

| Area | Observed behavior and implication |
|---|---|
| Offline save | `backend/pane_catalog.py` checks required files and executable availability even with `allow_missing_workspaces=True`. Validate structure and bindings independently for offline authoring. Keep full path and executable checks for launch. |
| Role and title | `config/default.template.jsonc` passes the membership title as `--role` and selects a title-based Markdown master. The catalog requires a safe filename stem and reserves Worker1–Worker8. Preserve imported role arguments, surface any mapping explicitly and avoid deriving privileges from the reporting tree. Repeated titles make title-only references ambiguous. |
| Provider arguments | Claude and Agy recipes supply the separator before model overrides. Codex leader and worker types already include it. Keep exactly one separator when adding overrides. The destinations are CLAUDE.md, GEMINI.md and AGENTS.md respectively. |
| Shared identity | Both larger fixtures resolve a1 to the same `Temp/a1` and `Temp/Scratch/a1`, and likewise for a2–a8. The catalog enforces name-based paths. Stage instructions and resume information by team and member. Saving an inactive team must leave active files untouched. |
| Activation | `backend/instance.py` scopes ownership to the profile. Different profiles have distinct locks. Serialize managed launches across windows and CLI at organization scope. Verify all outgoing sessions have exited before publishing incoming instructions, including when rosters are disjoint. Preserve ordinary unmanaged launches. |
| Geometry | `backend/layout_config.py` checks case-insensitive pane names and IDs, a 32-pane layout limit, complete rectangle references and a 12-column grid. Its rectangle check alone does not reject overlaps. Check for intersections in the wizard and retain explicit IDs across renames. |

## Reproduce

Run from the repository root with the project Python environment.

```powershell
data/.venv/Scripts/python.exe -B -m unittest tests.test_onboarding_baseline
```

The tests copy the fixtures and shipped defaults to a disposable root, create empty prerequisite files and block subprocess creation during preview. They need no personal profiles, installed providers or running services. The fixture names refer to test data only. Use the tests rather than launching these layouts.
