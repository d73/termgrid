# Profile automation design

Tracking [TermGrid #229](https://github.com/d73/termgrid/issues/229). See the [team workflow](operating-modes.md) for role responsibilities.

## Goal and current boundary

Give TermGrid profiles a way to opt into reviewed Python automations running inside aiChat. Start with TurboDev/DeepClean rule selection. Use this to prove event delivery, recovery and operator control before considering automated Job transitions.

**Today the operator switches rules manually.** Keep that behavior as the default. This proposal authorizes no automatic switches, live profile edits, restarts or Job changes. Existing profiles and startup `rules.txt` imports continue unchanged. Test with a separate room and profile. A profile folder alone does not isolate a shared aiChat room.

## Architecture

- **TermGrid** owns profile settings and rule files. Read a self-contained optional `automations.jsonc` through `backend/jsonc.py`. Resolve only profile-local files and reject traversal or links escaping the profile. Missing settings inherit shipped defaults, with automation disabled.
- **aiChat** owns the single active room policy, Away state, Jobs, rules, role filtering and execution history. Bind a validated profile bundle to an explicit room and profile generation via the authenticated local operator launch path. Send contents and hashes, never executable paths. Reject mismatched, stale or competing bindings. Negotiate support before enabling. Older installations remain manual.
- **Automation manager** registers built-in, reviewed Python handlers by ID. A handler declares event subscriptions and receives a read-only typed snapshot. It returns an action request with a reason or no change. Keep handlers deterministic and independent of storage and transport. No profile-supplied Python, expression evaluator, arbitrary shell actions or external broker.
- **Action services** validate the current binding, actor permissions, expected revision and action parameters. Only rule selection is allowed initially. All changes go through the owning service. No direct file mutations from handlers.

### Proposed profile settings

```jsonc
{
  "version": 1,
  "automations": {
    "operating_mode": {
      "enabled": false,
      "ruleSets": {
        "turbodev": "turbodev-rules.txt",
        "deepclean": "deepclean-rules.txt"
      }
    }
  }
}
```

When enabled, validate both complete imports using aiChat's tagged rule parser. Display configuration errors with file and line. Invalid updates keep the last valid rules and pause automatic changes. The settings select a built-in capability and its inputs. Conditions live in tested Python code.

## First automation contract

| Input | Contract |
| --- | --- |
| Events | Profile binding or recovery, committed Away change, committed Job lifecycle or classification change |
| Snapshot | Room and generation, input revision, Away enabled/source/period ID, active development count or unknown, rule selection and epoch, current Away period's DeepClean entry |
| Decision | Keep current rules or request `rules.set(name)` with reason and expected revisions |
| Outcome | Applied, unchanged, blocked, stale or failed, with correlation ID |

Publish after successful writes. Existing Away system records distinguish manual and idle transitions. Persist that origin with the Away period so restart never guesses. Define an explicit Job classification before enabling idle entry. Count Active development Jobs across the room, including blocked reviews. Exclude To Do, Closed and DeepClean QA. Unclassified Active work makes the count unknown. Do not infer from titles.

Evaluate these cases in order when automatic mode is explicitly enabled.

| Current facts | Desired result |
| --- | --- |
| Away cleared | TurboDev. Cancel any pending idle entry and clear the DeepClean latch. |
| DeepClean already entered in this Away period | Stay DeepClean even when defect Jobs open. |
| Manual Away | DeepClean immediately regardless of Job count. Preserve ongoing work. |
| Idle Away and zero Active development Jobs | DeepClean, including when the last Job finishes later. |
| Idle Away and active development | Stay TurboDev and reevaluate on Job changes. |
| Missing required facts | Hold selection, report why and retry on reconciliation. |

An operator rule edit or import suspends automatic selection until explicit resume. Disabling automation preserves current rules and cancels pending actions. Resume previews the outcome against fresh state. An old DeepClean selection cannot stand in for a new Away period.

## Delivery and recovery

1. Serialize evaluation per room. Coalesce duplicate signals and reread current state before committing. Reconcile on startup, reconnect and missed-event recovery. A stale decision is discarded and recomputed.
2. Store named sets independently and select by reference. Repeated text imports archive displaced rules in today's store. Avoid that churn. Atomically persist the selection, content revision, Away period latch, new rules epoch and pending handoff. Repeating the same selection and content has no effect.
3. Serve the same role-filtered snapshot to the active-rules API and MCP. Wrappers inject the replacement on the next wake. Display which agents have acknowledged the epoch. A running turn can still have old instructions. Recheck current authority and required checks at consequential operations.
4. Deliver one logical handoff to the configured Orchestrator for an actual transition. Use a durable transition ID to deduplicate retries and recover after a crash. If there is no unique recipient, show a pending handoff. Never guess an agent. A TurboDev return requests one report for the prior DeepClean run.
5. Expose a dry run and bounded history showing trigger, input revisions, decision, reason, outcome and duration. Retain the latest 500 evaluations per room, omit prompts, secrets and rule bodies. aiChat owns pruning. Keep pending deliveries separate. Isolate handler errors, bound retries and surface failures without blocking chat.

## Implementation plan and acceptance tests

- [ ] **1. Contracts and dry run.** Add snapshot types, built-in registration, post-commit signals and a preview-only decision function. Table-test every row above, including manual Away with unknown counts and returning before idle work drains. Prove preview performs no writes or wakes.
- [ ] **2. Profile integration.** Validate settings, rule imports and binding. Test missing settings, malformed tags, path escapes, unsupported peers, profile switches and two profiles targeting one room. Verify manual imports and startup remain compatible.
- [ ] **3. Rule selection.** Implement atomic selection and role-filtered delivery. Test duplicate events, rule edits during evaluation, write failure, stale generation and crash recovery. Verify no repeated archives or epoch changes for no-ops.
- [ ] **4. Operator controls and handoff.** Show Manual, Preview or Automatic, active set, reason, sync status, history and a disable control. Test offline Orchestrator, repeat delivery, manual override and restart between commit and wake.
- [ ] **5. Isolated pilot.** Compare preview with manual decisions for a full cycle. After explicit opt-in, verify one DeepClean run and one handoff report, including reopening work during verification. Demonstrate rollback to manual without losing active rules or Job history. Keep other profiles disabled.

## Future Job workflows

Reuse dispatch, snapshots, logging and action validation. Keep durable per-Job stages, permitted transitions and authorization inside the Job service. Bind approvals to the exact revision under review. A new commit invalidates stale evidence. Require explicit human decisions where applicable. A mode switch cannot clear required checks. Pilot a read-only suggested next step before permitting mutations.

Automatic merge, closure, agent substitution, arbitrary plugins, a visual editor and a general workflow language are outside this issue.
