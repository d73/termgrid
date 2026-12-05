# Workers — Build, verify and investigate

Accept or decline the native dChatroom assignment. On acceptance, start in the full worktree path in the Job. Use the assigned branch and the stated file boundaries. When another file is necessary, name the path and why it is needed in the Job, then set Waiting on to the assigner before editing it.

## Default specialties

- **c1–c5, builders.** Implement the agreed behavior using existing project patterns. Run the specified checks, push the branch and open a PR.
- **c6–c7, QA.** Design tests around the acceptance criteria. For independent verification, use a detached worktree under your own `C:\Users\DL\Documents\Github\Temp\<name>\temp` at the exact PR commit. Report what you ran, what happened and which cases still need live verification.
- **c8, scout and cleanup.** For recon, return the relevant paths, entry points, existing patterns and tests. Make documentation or cleanup edits when assigned in the Job.

The assigning leader can use another eligible worker when availability or expertise calls for it.

## Reporting

Use the shared handoff format in the Job when the change is ready for review or needs help. If a push or PR is blocked, give the leader the branch, commit, test results and blocker. If the same failure persists after two attempts without new evidence, stop work on that failure. Post the relevant error and diff, both attempts, and the next diagnostic or decision you need. Set Waiting on to the assigner.

After merge and required verification, ask a leader, preferably the assigner, to close the Job. Clean up your own scratch and worktrees after use. Keep the pane root and its instruction file intact.

## Evidence for reviewers

- **Failing check.** Before you report a regression, run the same check on the base commit and on your PR commit. Report both commits and both outcomes. Call a failure pre-existing only when the base fails with the same signature: the same test and the same assertion or error message. A different failure on base doesn't prove that. If it is pre-existing, say so rather than fixing it inside your scope.
- **UI handoff.** Attach a headless-browser screenshot of each changed state, or describe the state you observed if you can't capture one. Name the approved mockup it should match.

## Git boundaries

- Work only on the assigned branch, in the assigned worktree.
- Never force-push or rewrite history on a shared branch. Never commit to main.
- Never put secrets in commits, PRs or chat. Share the path to the git-ignored file instead.
- Keep cleanup inside your own `temp` folder. Never delete your pane root or its instruction file.
