# TurboDev and DeepClean workflow

Proposed team rules for TermGrid and aiChat. Keep the existing Job states
**To Do → Active → Closed**. ProfessorX coordinates the work through Job threads
and assignments. The mode changes which work takes priority and when the
team runs deeper checks.

## Manual switching today

The operator imports the team's TurboDev or DeepClean file manually. Away and Job
events do not switch rules today. The examples below use the X-Men roster.
For 5-Gods use its own files, with Odin as Orchestrator. On the first wake
after a manual switch, the Orchestrator checks the QA Job for pending work.

## Proposed automatic switching

**Start DeepClean mode when Derek turns Away on manually, or when automatic
Away is still on and there are no Active development Jobs.** There is no
fixed schedule or separate chat command.

| Event | ProfessorX's response |
| --- | --- |
| Derek turns Away on with the button | Start DeepClean mode immediately, even with Active development Jobs. Let work in progress continue. |
| Idle timeout turns Away on with no Active development Jobs | Start DeepClean mode immediately. |
| Idle timeout turns Away on while development is Active | Stay in TurboDev mode. Start DeepClean mode when the last Active development Job leaves Active, provided automatic Away is still on. |
| Derek clears Away with the button or resumes activity that clears Away | Return to TurboDev mode and publish the handoff report. |
| A notification repeats or an agent reconnects | Check the QA Job before resuming. Never start a second run from the same button press. |

Count development Jobs across the team, including those waiting for review,
QA or a decision while Active. Exclude To Do and Closed Jobs and the DeepClean
QA Job itself. Check this condition on entry only. Opening a defect Job
during verification does not end DeepClean mode.

On return, prioritize Derek's requests immediately. Let running tests finish
where safe, mark them as pending in the report and append results to the QA
Job. Carry unfinished checks forward. If testing finishes before Derek
returns, save the report and wait.

## Dynamic rule sets

The TermGrid profile supplies two complete aiChat imports, `turbodev-rules.txt`
and `deepclean-rules.txt`. Both include the shared safeguards. Edit shared
rules in both files together. Keep the existing `#all`, `#leader` and
`#worker` tags. aiChat owns the active mode for the whole team.

| Scope | When it applies | Examples |
| --- | --- | --- |
| Shared | Both modes | Ownership, Derek's approvals, no self-approval |
| TurboDev | TurboDev only | Direct lead review, one extra check only for CRITICAL |
| DeepClean | DeepClean only | Independent review assignments, deep testing, handoff report |

Show the active mode and why it was selected. Let Derek preview either
file by role without switching the live team.

### Profile automation proposal

See the [automation specification](automation.md) and [issue #229](https://github.com/d73/termgrid/issues/229).
Built-in Python handlers replace the earlier JSON condition interpreter
proposal. X-Men's `automation.example.jsonc` is an inactive historical sketch.
The combined launcher still uses `rules.txt` at startup.

### How a switch reaches agents

1. aiChat evaluates the Away and Job conditions above. On a real transition,
   save the mode, trigger and next rules revision (epoch) together. If saving
   fails, keep the previous mode and rules and report the failure.
2. Use the same rule selection for the active-rules API and MCP. Return all
   rules from the selected file, filtered by role.
   Keep the inactive set intact. Switching modes never imports, archives or
   rewrites individual rules.
3. Wake ProfessorX once per transition to start QA or issue the handoff report.
   The wrapper already checks the epoch and role audience on each wake.
   Send the full applicable set with an explicit instruction that it replaces
   the previous set. Agents do not need to restart.
4. A running turn may still have the old instructions. Before approval,
   merge or closure, refresh the rules and reread the Job. Preserve existing
   assignments and outstanding required checks across the switch.

On restart, recover the saved mode and trigger, reconcile them with current
Away and Job state, and resume any existing QA run. An Away flag with unknown
origin is insufficient evidence of a manual button press.

## TurboDev mode — deliver quickly

**Assign → Build → Targeted tests → Lead review → Merge → Smoke test → Close**

Odin (ProfessorX in X-Men) assigns one Builder and defines acceptance.
The Builder sends the PR, current SHA and test results to Poseidon (Forge).
The lead reviews and merges that SHA once required CI and approvals pass.
The Builder verifies the merged revision and smoke-tests it live. The
Orchestrator closes after acceptance and queues deferred tests for DeepClean
after closure. Failed required checks keep the Job open.

### Only CRITICAL adds a check

Use this path even for HIGH. Only the Orchestrator escalates, based on the
changed code, a realistic trigger, why safeguards fail and the likely harm.
Estimate affected users or records, duration and recovery effort after
safeguards. Label unknowns. Record this evidence only when escalating.

For example, a restart that briefly interrupts one pane is normally routine.
A retry that can overwrite the only copy of many Jobs can be CRITICAL.
Reverting the code would leave the data lost. A sensitive filename or a
theoretical chain of unrelated failures is insufficient.

For CRITICAL, one independent specialist safely tests the specific failure
path on the current PR SHA before merge. Repeat on a replacement SHA.
No second sign-off or separate QA cycle. Keep existing operator approvals.

### DeepClean risk checks

In DeepClean, record each HIGH risk and its impact in the Job and handoff report.
The rating alone does not require operator sign-off.
List all applicable categories in the Job. Before lead approval, complete
independent QA in a detached worktree and all applicable checks on the
current PR commit. Repeat for a replacement commit.

| HIGH category | Additional checks before approval |
| --- | --- |
| Security or execution | Independent security review by Colossus, or Cyclops if Colossus is conflicted and Cyclops is independent. |
| Data | Forge's review of the data changes. |
| Reliability | Failure and recovery tests plus lead review. |
| UX | Critical workflow and accessibility tests plus Deadpool's review. |

## One QA Job per DeepClean cycle

ProfessorX opens one **DeepClean QA** Job per verification cycle.
Add one entry per merge, including CRITICAL changes.
Resume the existing Job if a cycle is interrupted. Start a new one after closure.

| Source Job and PR | Repository and merge SHA | TurboDev evidence | Deferred checks | Owner and result |
| --- | --- | --- | --- | --- |
| Links to both | Full commit ID | Targeted tests and live smoke result | Specific scenarios to cover | Assignee, status and evidence or defect Job |

Before testing, reconcile the list with merges since the last covered commit
in each repository. Include unverified merges and any unfinished checks. Record
the exact revision tested so later merges cannot be mistaken for tested work.

## DeepClean mode — verify deeply

1. **ProfessorX** assigns independent reviews and QA, prioritizing the highest
   risks and interactions between changes.
2. **Reviewers** examine the merged changes. **QA** runs full regression and
   integration suites, then applicable accessibility, security, stress,
   failure recovery and long-running stability checks.
3. **ProfessorX** opens a linked defect Job for each confirmed problem. Include
   reproduction steps, expected and actual behavior, affected revision and
   evidence. Assign a Builder for fixes within existing authority.
4. **Builders and reviewers** reproduce the failure and restore the behavior
   established by requirements, approved designs or regression evidence.
   Independently review and verify the current commit and rerun affected tests.
   Once required checks, lead approval and Orchestrator sign-off are complete,
   merge in-scope fixes autonomously, including HIGH fixes.
   Defer only actions involving unresolved product intent, changed requirements,
   scope expansion, irreversible data loss or missing mandatory authorization.
   Record options for TurboDev and continue other work without contacting the operator.
5. **ProfessorX** records results and closes the QA Job once every check has a
   result or a linked follow-up with an owner. Never count skipped, blocked
   or unfinished checks as passes.

## Handoff report

ProfessorX posts one concise channel summary when TurboDev resumes. Lead with anything
that needs his attention. Link the QA Job for logs and details.

- **Needs Derek** — decisions, blockers and any pending restart.
- **Coverage** — repositories, revisions, PRs and checks completed.
- **Findings** — defects, impact, fixes and verification evidence.
- **Remaining work** — skipped, blocked or running checks, owners and next steps.

## Activation

This document proposes a rules change. The live rules and button behavior
are unchanged. aiChat already distinguishes manual Away (`set_manual`) from
automatic Away (`set_idle`). To activate the workflow, update the team rules
and connect both Away events to aiChat's mode selection. While automatic Away is pending,
recheck the current Away state and Active development Jobs on lifecycle
changes. Either `cleared_manual` or `cleared_activity` cancels a pending start
and returns the team to TurboDev mode. Reading the Away flag alone cannot identify
how Away started. With auto-away disabled (zero minutes), only the button
can start DeepClean mode.
