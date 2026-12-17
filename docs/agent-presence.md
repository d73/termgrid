# Replace terminal-based agent orchestration with a protocol-driven Agent Runtime

**Proposed for [#206](https://github.com/d73/termgrid/issues/206) · [Phase 1](roadmap.md)**

See [Managed agents on Windows](managed-agents.md) for the implemented subset,
live verification results and rollout instructions. The following describes
the target architecture, including capabilities still under evaluation.

From the aiChat roster, a manager should be able to tell who is working,
what needs a decision and which assignments are at risk. A quiet terminal
alone never changes an agent's state. Opening a terminal is optional.

## Architecture

TermGrid should own the lifecycle of managed agent sessions. Today aiChat's wrappers poll terminal snapshots, match patterns for activity and input, and inject wake prompts. Those estimates can affect Job assignments. A provider UI change, quoted prompt or quiet tool call can therefore change routing.

Give TermGrid and aiChat a shared, bidirectional Agent Runtime. Each managed session has one command owner. Multiple windows can observe it. Closing a view leaves the session running.

```mermaid
flowchart TD
  Chat[aiChat · Jobs and routing] <--> Runtime[Agent Runtime]
  Grid[TermGrid · managed panes] <--> Runtime
  Runtime <--> Codex[Codex App Server adapter]
  Runtime <--> Claude[Claude Code adapter]
  Runtime <--> ACP[ACP adapter · Antigravity]
  Grid <--> PTY[Traditional terminal · PTY]
```

| Boundary | Responsibility |
| --- | --- |
| TermGrid | Supervise processes, bind the agent and workspace, enforce session ownership, render managed panes and preserve ordinary terminals. |
| Runtime | Negotiate capabilities, serialize commands per session, correlate responses, maintain current execution state and recover after disconnects. |
| Provider adapters | Translate [Codex App Server](https://learn.chatgpt.com/docs/app-server), [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) or bidirectional CLI JSON, and [Antigravity ACP](https://antigravity.google/docs/ide/extensions/acp/) into one internal contract. Verify support by installed version. |
| aiChat | Own registration, Job lifecycle, review, human decisions, dispatch policy, handoff and audit. Keep MCP for agent access to tools and Job operations. |

## Session contract

- **Commands** — Discover capabilities, create or resume a session, send a message, interrupt a turn, answer a specific request, read a snapshot, subscribe and close. Return explicit unsupported results. Preserve the selected account, workspace, instructions, MCP tools and approval policy.
- **Events** — Normalize session ready/disconnected, turn started/completed/failed/cancelled, tool started/finished, input and approval requested/resolved, provider suspended/recovered and authentication required. Keep detailed tool activity separate from root turn completion.
- **Identity** — Bind a versioned event to room, team, agent registration, provider session, generation, sequence and observation time. Correlate command, turn, Job and request IDs where applicable. Only an authorized actor may resolve a current request once.
- **Delivery** — Distinguish queued, accepted and terminal outcomes. If delivery becomes uncertain, reconcile before retrying. Never blindly replay a turn or fall back to keystrokes. Deduplicate events, reject retired generations and refresh from a snapshot after sequence gaps.
- **Isolation** — Authenticate local clients, enforce workspace scope, bound buffers and keep control credentials outside worker processes. Persist only required recovery metadata and audit facts. Exclude raw transcripts, secrets and provider errors from presence records.
- **Compatibility** — Managed panes render structured activity. Native terminal attachment requires verified same-session support and one writer. Traditional PTYs remain available. Never use guessed screen state to authorize dispatch, approvals or handoff.

## Delivery order

1. #212 verifies supported operations, billing, account compatibility and native attachment on Windows.
2. #213 defines the runtime contract, fake adapter and conformance suite.
3. #214 Codex, #215 Claude Code and #216 Antigravity implement the contract independently.
4. #217 connects aiChat and TermGrid to the same facts. Start with the fake adapter while provider work proceeds.
5. #218 migrates per provider, verifies rollback and removes scraping and injected input from managed execution.

Coordinate the decision inbox with #204, the inspection drawer with #209 and team-wide controls with #211. Those features remain in their own issues.

## What the manager sees

In the [invoice example](vision.md#a-day-in-the-proposed-workspace), Lee
submits a patch to Sam. Lee's row changes to **Waiting on Review · Sam · #42**.
Sam's provider then confirms a usage limit. The room updates Sam's row and
adds a card in the affected Job thread.

> **Sam · Rate-Limited** · Claude usage limit reached<br>
> **#43 · Check concurrent requests** · Sam still owns this Job.<br>
> Provider retry estimate 2:30 PM PST · Automatic handoff at 2:10 PM PST<br>
> **Hand off now** · **Wait** · **Open Job**

The card shows two independent times. Waiting for the provider can take
longer than the room allows before offering the Job to another worker.
**Wait** acknowledges the alert and leaves the displayed deadline in effect.
If Sam recovers before transfer, the same card records recovery. If a new
worker has accepted, the card names that worker and Sam stays off the Job.
Lee's review request stays open until the review workflow changes it.

## State rules

Track connection, execution, provider availability, interaction, Job state and source health independently. A healthy connection alone cannot establish a running turn.

aiChat computes one primary label per registered agent from connection,
provider, Job and turn facts. Use the first matching row below. Retain the
other facts in details, including open incidents while offline. Filter Job
facts by viewer access before selecting the label or showing counts.

| Label | Required evidence | Action or clearing event |
| --- | --- | --- |
| Offline | Current registration disconnected or expired under the room's existing connection policy, or bound agent process confirmed stopped | Reconcile on fresh registration. Closing a browser or losing a tile socket has no effect. |
| Blocked on You · Sign-in required | Verified provider authentication failure requiring operator intervention | Open local sign-in instructions. Clear only on verified readiness or successful authenticated work. |
| Rate-Limited | Confirmed quota or spend exhaustion, or a verified provider suspension that prevents further requests | Show specific cause and retry estimate if known. Require verified recovery. |
| Blocked on You | Open request explicitly addressed to the manager for input or approval | Open the decision. Clear on answer, withdrawal or closure. Other viewers see who is needed. |
| Waiting on Review | A submitted revision has an outstanding review request | Open that revision and name the reviewer if assigned. Clear on verdict, withdrawal or supersession. |
| Working | Verified current main turn started and remains active | Clear on completion, cancellation, failure or loss of source continuity. |
| Idle | Verified ready with no active turn or higher-priority condition | Show the last confirmed completion and Job link when available. |
| Status unavailable | Connected, with insufficient current evidence | Show the missing source or last verified update. Never infer a successful finish. |

**Idle** and **Status unavailable** cover finished and unobservable sessions.
A Job assignment, a generic dependency, a mention or terminal output cannot
establish a turn, review or decision. Preserve ordinary “Waiting on Alex”
dependencies in Job details. A turn ending never closes a Job.

For concurrent Jobs, show the highest-priority condition, then the oldest
open request of that kind, breaking ties by Job ID. Show other visible Jobs
and ongoing work in details. A pending review on one Job does not suspend
another. Resolve each condition independently and recompute on every change.

## Surfaces and actions

- **aiChat roster and `/status`** use the same snapshot. Show a labeled
  indicator, reason, last change and link to the relevant request or Job.
  Reading this snapshot costs no provider call. Suppress status follow-up
  wakes for unavailable agents.
- **TermGrid pane header** keeps process controls and process status separate.
  Show the bound agent's label and accessible details. If room sync fails,
  mark room state stale, retain verified local provider alerts and hide stale
  actions. Unpaired shell panes keep their current UI.
- **Chat** updates one card per affected Job and incident in its authorized
  thread. With no Job, show one operator alert in the roster. Update in place
  for reason, deadline, offer, resolution or ownership changes. Never post
  routine turn transitions. Use keyboard-accessible actions, text alongside
  color and polite announcements only on meaningful changes. Render times
  with date when needed and local zone. Omit unknown retry estimates.

| Incident | Routing and manager choices |
| --- | --- |
| Quota, spend limit or both | Keep the [quota-pause v1 policy](https://github.com/d73/aiChat/blob/main/docs/quota-pause-v1.md). Pause new automatic assignments and wakes. Offer **Hand off now** or **Wait**. Show the worker deadline, or “Manual handoff only” when grace is zero. Preserve immediate assigning-leader delegation. |
| Confirmed temporary provider suspension without exhaustion | Pause routing, keep ownership and offer **Hand off now** or **Keep paused**. No automatic transfer or leader delegation. A single transient 429 is insufficient. |
| Sign-in required | Pause routing, keep ownership and offer **Fix sign-in**, **Hand off now** or **Keep paused**. Never request credentials in chat. No automatic transfer or leader delegation. |

**Keep paused** acknowledges the incident and retains the assignment until
verified recovery or manual handoff. Pausing controls room dispatch only.
It sends no keystrokes, starts no paid probes and never switches accounts,
models or permissions. If multiple incidents apply, any unresolved incident
keeps routing paused. A confirmed quota episode retains its own v1 deadline.

Only the verified operator, assigning leader or authorized lifecycle delegate
can initiate handoff. Recheck authority, Job version, owner, incident and
recipient eligibility atomically. Use aiChat's existing offer and acceptance
flow, preserve the checkpoint and worktree, and enforce reviewer independence.
If nobody qualifies, show “No eligible replacement” and retain ownership.
Audit the actor, reason and outcome in the Job history.

## Presence reporting contract

Today [TermGrid's quota interpreter](../backend/quota_pause.py) supports
normalized Claude events and [pane binding](../backend/panes.py) checks the
generation. Managed panes use [direct runtime reporting](managed-agents.md#local-trust-model).
Legacy panes have no verified event bridge. The
[browser presence socket](../backend/api/ws_routes.py) tracks UI clients.
Neither it nor ConPTY output establishes provider activity.

The following reports send runtime facts into aiChat while the services remain separate. Commands and approvals use the runtime contract above.

1. **TermGrid owns execution evidence.** Bind each source to the registered
   room, agent, pane generation and provider session. Accept structured,
   authenticated main-session events only. Reject replays, subagent turns,
   pasted output and untrusted hooks. Silence is safe while the source
   remains connected. On source loss invalidate volatile turn facts and
   request a fresh snapshot. Preserve unresolved provider incidents.
2. **Reuse the quota v1 report format.** Send confirmed exhaustion and
   its recovery through `POST /api/quota-pause/v1/reports`. Preserve its
   sequence, reason codes and original acceptance time. Never encode auth
   failures or temporary throttling as exhaustion.
3. **Proposed separate presence channel.** Send a full snapshot on binding,
   change and reconnect to `POST /api/agent-presence/v1/reports` on the
   paired loopback origin. Example payload follows.

   ```json
   {
     "version": 1, "agent": "sam", "session": "opaque-generation", "seq": 17,
     "turn": "unknown", "auth": "required", "throttle": "clear", "retry_at": null
   }
   ```

   Require all fields. Accept `turn` values `working|idle|unknown`, `auth`
   values `required|clear|unknown` and `throttle` values `paused|clear|unknown`.
   Only a verified clear resolves its corresponding incident. Unknown retains
   any open incident. Retry time is UTC RFC 3339 for a confirmed throttle,
   otherwise null. Use null for ambiguous times. Never infer recovery from
   a clock, reconnect, prompt or unrelated successful event.
4. **aiChat owns acceptance and display.** Use a separately scoped,
   generation-bound lease for trusted local managed teams. Validate the
   binding and positive increasing sequence per channel before mutation.
   Accept exact retries once, reject conflicting or stale reports, and retry
   transient transport failures in order with bounded backoff. Persist the
   watermark and incident changes together. Reconcile before routing after
   restart. Retire old bindings on replacement and reject late events.
   A new generation needs its own evidence before inheriting work.
5. **Return the derived view.** aiChat publishes a viewer-filtered snapshot
   on subscription and revisioned updates on change. TermGrid forwards
   matching updates via the [pane socket](../backend/terminal_session.py)
   and initial pane snapshot. Discard old generations and revisions. Refetch
   after gaps. Keep Job mutations in aiChat. Older clients retain quota v1.

Keep credentials outside panes and logs. Store only normalized facts,
timestamps, routing decisions and references. Discard volatile facts at
retirement and retain completed actions under existing Job retention.
Never store raw provider errors, prompts or transcripts for presence.

## Delivery and acceptance

After the feasibility and runtime work, ship shared synthetic fixtures and the aiChat consumer first, then TermGrid
display and session-bound producers. Enable each of Claude Code, Codex and Antigravity
independently after its source passes the same evidence tests. Where registration
binding or event provenance is unavailable, keep automatic reporting disabled
and show the coverage gap. Job-derived states remain useful in that mode.

Verify the following with isolated registrations, Jobs and a controllable clock.

| Scenario | Pass condition |
| --- | --- |
| Quiet turn, then completion | Ten minutes without output leaves Working unchanged. Verified completion shows Idle unless a higher condition applies. A disconnected source yields Status unavailable. |
| Review and manager input overlap | The decision wins. Answering reveals the pending review. A superseded revision disappears. A restricted viewer learns no hidden Job details. |
| Forged evidence | Identical limit text in output, history or chat, an unbound hook, a transient 429 and a retired session cause zero alerts or routing changes. |
| Real limit and replay | Both UIs and `/status` agree. Repeated reports and retry-time edits keep one card and the original deadline. Passing the retry time alone changes no authority. |
| Auth or temporary suspension | No quota timer starts. Acknowledgement keeps work paused. Verified recovery releases only still-owned work, once. |
| Manual handoff races the timer | At most one effective transfer. Recovery before automatic acceptance cancels that offer. Later recovery cannot reclaim transferred work. Unauthorized and ineligible attempts change nothing. |
| Restart or team switch | Reconnect restores current facts without duplicate cards. A late report from the previous generation cannot clear a new incident. Closing a browser leaves agent presence intact. |
| Mixed versions and accessibility | Legacy quota badges still work. Unsupported adapters never guess. Keyboard and screen-reader users can identify the cause, deadline and available actions. |

For each provider, record which signals passed end to end from a verified
source through the roster, Job card and pane. Run the end-to-end suite with screen polling and input injection disabled. Synthetic tests alone do not
establish live provider support.
