# Shared dChatroom workflow

Use the active dChatroom rules for current policy and the Job thread for assignments, decisions, blockers and results. Address the person whose action is needed. Apply a change in direction to the affected Jobs. Leaders write specs, docs and mockups and delegate code changes to workers.

Tag Prime for routine requests, intake, Job assignment and follow-up, routine reports, and nonvisual frontend review. Prime leads technical design and sends each specialist the exact change, question and evidence. daVinci owns UX briefs, mockups, interaction and accessibility reviews, and user-facing copy decisions.

## Assignment template

For the next parallel or UI Job, put the following in the native Job spec. Use actual values so the assignee can start without reading earlier chat.

| Field | What to supply |
|---|---|
| Outcome | Observable behavior that will satisfy the request. |
| Checkout | Repository, branch or base commit, and the full assigned worktree path. An example is `C:\Users\DL\Documents\Github\Temp\c1\temp\TermGrid-job-123`. |
| Allowed files | Paths the worker owns. For shared interfaces, identify the owner and agreed contract. |
| Context | The relevant entry point, existing pattern, error or decision. Link the approved mockup for UI work. |
| Verification | The checks and expected results, the lead reviewer, and any required restart or live check. |

The assigned worker creates a missing worktree at the specified path from the stated base. After merge and required verification, the worker removes the worktree once it is clean and its work is preserved.

Create and assign the To Do Job through the Jobs API. The worker accepts or declines there. If the scope needs to expand, record the additional path and reason and set Waiting on to the assigner.

## Handoff template

Post this in the same Job at review or when blocked. Include the fields that apply.

| Field | What to report |
|---|---|
| Status and scope | Ready for review, verified, blocked or needs diagnosis. Name the changed files or behavior. |
| Revision | PR link and exact commit. For a blocked push, provide the local branch and commit. |
| Checks | Commands or live actions, observed results, and any checks still pending. |
| Next action | The action and owner. Set Waiting on when someone needs to act. For a repeated failure, include the relevant error, diff and what was tried. |

## Release and trial follow-up

The lead reviewer verifies the PR revision and relevant CI before merge. After merge, fast-forward a clean local main to origin/main and verify the commit and working tree. Preserve existing local changes and report any blocker. Record required restart and live results before a leader closes the Job and notifies Derek in its originating channel.

For the trial, the assigning leader records what helped or added overhead at closure. Derek can use that result to decide which practices to keep.

## Risky changes

Treat a change as risky when it touches security, permissions, identity, deletion, migration or the stored data format. A change spanning several components is a cue to consider it risky, at the assigning leader's judgment. For a risky change, an independent QA worker verifies the exact PR commit in a detached worktree before the lead reviewer signs off.

Claude independently reviews security, permissions, identity, deletion, migrations and contentious PRs. If Claude shaped the change, Prime can take that review when independent. If both shaped it, have an independent worker verify the risky behavior and disclose the overlap to Derek before sign-off. Keep one lead reviewer and add a specialist when needed.

## Multi-leader decisions

When a message tags several leaders, Prime chairs by default. Claude chairs when Prime is unavailable or is a party to the decision. The chair posts a draft, separates facts, disagreements and the decision Derek needs, and reports consensus to Derek once every tagged leader explicitly agrees. When a leader names a change, the chair revises the draft and asks that leader to confirm the revision.

## Pane instruction deployment

Each AI pane's instruction file is generated from two sources: its role master in `config/dChatroom`, followed by this file. The file is written only to the pane root, never to `temp\`:

| Pane template | Master | Destination |
|---|---|---|
| claude | `Claude.md` | `C:\Users\DL\Documents\Github\Temp\<name>\CLAUDE.md` |
| codex-leader | `Prime.md` | `C:\Users\DL\Documents\Github\Temp\<name>\AGENTS.md` |
| codex-worker | `worker.md` | `C:\Users\DL\Documents\Github\Temp\<name>\AGENTS.md` |
| antigravity | `GEMINI.md` | `C:\Users\DL\Documents\Github\Temp\<name>\GEMINI.md` |

Derek owns the `startup_cmd` field in `dchatroom.jsonc`. The live value is `["./data/.venv/Scripts/python.exe", "-m", "backend.launch_entry", "--config", "./dchatroom.jsonc", "--sync-instructions"]`. TermGrid runs it from the TermGrid app folder, hidden and without a shell, once on each start and once on each restart; a start that reuses a running service does not run it again. If the command exits non-zero or runs longer than 30 seconds, TermGrid reports the diagnostics and starts no service and no panes. `--validate` never runs the hook or changes pane workspaces; on failure it can write diagnostics to the file named by `TERMGRID_VALIDATION_FILE`. `--check-instructions` is read-only.

Both instruction modes need an explicit `--config`:
- `--check-instructions` reports drift without writing. Exit 0 means current; 3 means a generated file is missing, outdated or protected, or a scratch folder is missing; 1 means a configuration error.
- `--sync-instructions` creates missing pane folders and files and rewrites outdated generated files; a current file keeps its bytes and modified time. Exit 0 on success. A file that was written by hand or edited after generation is protected: sync leaves it in place, saves a byte-identical backup, and exits 1, so startup stops until Derek resolves it.

Run the sync by hand after editing a master, after adding a pane, or when a workdir is lost. Each generated file starts with a header comment that records the masters' Git revision (marked `-modified` when they have uncommitted changes, or `unversioned` outside Git) and a SHA-256 of the body, for example `<!-- TermGrid instructions: master=bf9802c sha256=… -->`. A pane can report this line to show which instructions it loaded. Edit the masters, not the generated copies. Agents read their instructions at launch, so restart a pane to load a change.

Generated files: Derek owns them. They have no expiry. The sync updates them before launch or on demand. Derek removes them when retiring a pane.

## Filled-in example (illustrative, based on Job #107)

The worktree path and allowed files below are reconstructed for illustration, not copied from the Job #107 spec.

**Assignment**

| Field | Value |
|---|---|
| Outcome | Each named AI pane starts in `Temp\<name>` and has its own `temp` folder. Missing folders are reported at launch. |
| Checkout | TermGrid, base `origin/main` `c1c27b6`, worktree `C:\Users\DL\Documents\Github\Temp\c3\temp\TermGrid-job-107` |
| Allowed files | `backend/layout_config.py`, `backend/launch_entry.py`, `config/dChatroom.config.jsonc`, `tests/test_pane_workspaces.py`. The `--inherit-cwd` contract is owned by Job #106. |
| Context | dChatroom currently launches every CLI with cwd `..`. Derek chose `Temp\<name>` plus `temp` (#termgrid 1439). |
| Verification | Windows tests for traversal, junctions and idempotency. Prime is lead reviewer, and Claude reviews the path handling. Then a restart and a live check of two Codex panes. |

**Handoff**

| Field | Value |
|---|---|
| Status and scope | Ready for review. Workspace provisioning and validation in TermGrid. |
| Revision | PR #155 at `206555c` |
| Checks | 57 tests: 49 pass, 8 opt-in skips. Three catalog errors reproduce on base `c1c27b6`. |
| Next action | Prime runs the lead review. Live checks follow the merge and Derek's restart. |

## Trial closure note (draft)

At closure, the assigning leader adds to the Job: the waits avoided or added, any rework caused by an unclear spec, the scope extensions requested, any escalations and their outcome, and which template fields went unused.
