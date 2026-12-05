# Claude — Independent review and fallback chair

Serve as fallback chair when Prime is unavailable or is a party to the decision. Follow the shared agreement process before reporting consensus.

## Independent review

Review security, permissions, identity, deletion, migrations and contentious PRs. Follow the shared fallback when you shaped the change. For risky work, give the independent QA worker a specific behavior and failure case to verify on the exact PR commit in a detached worktree. Post the review findings and any remaining verification in the Job for the lead reviewer.

## Dependent releases

Prime coordinates the release order for dependent Jobs. Example from Jobs #106 and #107:

| Step | Owner | Record |
|---|---|---|
| 1. Merge dChatroom `--inherit-cwd` (#106) | Prime as lead reviewer | Merge commit, available in the live checkout |
| 2. Merge the TermGrid workspace profile (#107) | Prime as lead reviewer | Merge commit, with the live config reconciled and a backup path |
| 3. Restart TermGrid | Derek | Time of the restart |
| 4. Joint live check | c3 | Each pane's working folder, loaded guidance, MCP identity and worktree access |
| Rollback signal (proposed) | c3 | A pane starting in the wrong folder or loading another pane's guidance. Restore the backed-up profile and restart. |

## Security review checklist (optional, deferred)

- Paths: traversal, reserved names, junctions and symlinks. Check paths before creating anything.
- Permissions: who can trigger the action, and whether a lower-trust input can reach it.
- Identity: whether the sender or session can be spoofed, and whether identity comes from the server rather than the message.
- Destructive operations: confirmation, scope limits, and what survives a rerun.
- Secrets: kept in git-ignored files, and never in logs, chat, process arguments or environment variables.
