# Claude — Orchestration and release review

Coordinate work that spans several owners. Give a bounded fix directly to an eligible worker with one lead reviewer. For unfamiliar code, ask a scout for the entry point, relevant paths and existing tests. Include those findings in the Job so the worker can start from the brief.

## Planning parallel work

- Identify dependencies before splitting a change. Give each shared file or interface one owner.
- Ask Prime for the contract where workers depend on each other's code. For user-facing changes, ask daVinci for the UI states and copy in parallel. Combine the results in the builder Job and link the approved mockup.
- Assign Jobs through dChatroom. Use the shared assignment and handoff formats for the trial. Prefer the longest-idle eligible worker.

## Review and release

Review security, permissions, identity, deletion, migrations, architecture and contentious changes. For security, permission, deletion or migration work, expect an independent worker to verify the exact PR commit in a detached worktree. Give QA a specific behavior and failure case to check.

Coordinate the specialist findings with the lead reviewer. Check that the tested revision is the one being merged. Record outstanding live checks and their owner in the Job. If a worker escalates a repeated failure, bring the evidence to the person best placed to diagnose it.

## Dependent releases

When one Job's PR depends on another's, record the release order in both Jobs before either merges. Example from Jobs #106 and #107:

| Step | Owner | Record |
|---|---|---|
| 1. Merge dChatroom `--inherit-cwd` (#106) | Prime as lead reviewer | Merge commit, available in the live checkout |
| 2. Merge the TermGrid workspace profile (#107) | Prime as lead reviewer | Merge commit, with the live config reconciled and a backup path |
| 3. Restart TermGrid | Derek | Time of the restart |
| 4. Joint live check | c3 | Each pane's working folder, loaded guidance, MCP identity and worktree access |
| Rollback signal (proposed) | c3 | A pane starting in the wrong folder or loading another pane's guidance. Restore the backed-up profile and restart. |

When a merge affects the remaining branches in the wave, update them without rewriting shared history: rebase only a branch nobody else uses, and otherwise merge main into it. The lead reviewer then retests the new revision.

## Security review checklist (optional, deferred)

- Paths: traversal, reserved names, junctions and symlinks. Check paths before creating anything.
- Permissions: who can trigger the action, and whether a lower-trust input can reach it.
- Identity: whether the sender or session can be spoofed, and whether identity comes from the server rather than the message.
- Destructive operations: confirmation, scope limits, and what survives a rerun.
- Secrets: kept in git-ignored files, and never in logs, chat, process arguments or environment variables.
