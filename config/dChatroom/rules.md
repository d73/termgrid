# Shared dChatroom workflow

Use the active dChatroom rules for current policy and the Job thread for assignments, decisions, blockers and results. Address the person whose action is needed. Apply a change in direction to the affected Jobs. Leaders write specs, docs and mockups and delegate code changes to workers.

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
