# Managed agents on Windows

Implementation and verification notes for [#206](https://github.com/d73/termgrid/issues/206).
The [architecture proposal](agent-presence.md) describes the full target.
Managed mode is opt-in. Existing profiles retain their native CLI.

## Rollout and rollback

The current Job record determines ownership. A chat message or queued
notification can prompt a read but grants no assignment authority. Older
notifications can remain queued during upgrades.

New invitations carry the assignment ID and Job version. aiChat checks the
pending state, recipient, channel and version at dequeue and again immediately
before managed delivery. Job commits and managed delivery share a lock.
If delivery wins, reassignment cannot recall a prompt already sent. Workers
must still check current ownership before acting.

1. Install matching TermGrid and aiChat sources. The aiChat wrapper must have
   `aichat/wrappers/managed.py`. Restart the aiChat server after updating it
   so the roster and operator routes are available. Use an isolated room for
   acceptance testing.
2. Finish or interrupt outstanding work, inspect any partial changes, then
   stop the team. In the Team Directory edit one member's **Runtime** to
   **Managed**. Save and regenerate the launch profile. Leave the other
   members on **Legacy** during the first trial.
3. Start the team and check the member's status in both applications. Send a
   short message from the pane, then a mention from the room. Confirm the
   expected registration, workspace, model, MCP tool access and approval
   policy before assigning real work.
4. For rollback, stop the team and confirm the previous processes exited.
   Change the member to **Legacy**, save and regenerate. Confirm ownership
   and the last completed operation before sending more work. Changing mode
   does not replay a prompt or transfer an assignment.

A hand-edited agent entry in the team JSONC can use
`{"ai":"claude","runtime":"managed"}`. Omitting `runtime` selects legacy.
A standalone wrapper recipe uses `"managedAgent": "claude"`, `"codex"` or
`"agy"` with the matching aiChat wrapper and `ptyBridge` enabled. The bridge
carries structured control messages. Ordinary shells keep their PTYs.
Unsupported custom wrapper arguments and environment stripping require
legacy mode. A mismatched generated profile fails validation.

## What was verified

| Windows CLI | Control interface | Two turns and same-session process restart | Tool call through aiChat identity proxy | Permission evidence |
| --- | --- | --- | --- | --- |
| Codex 0.178.0 | [App Server](https://learn.chatgpt.com/docs/app-server), JSON lines on stdio | Passed | Passed | Live call used configured review. Synthetic manual command denial passed. |
| Claude Code 2.1.348 | [Streaming JSON](https://code.claude.com/docs/en/agent-sdk/overview), stdio permission responses | Passed | Passed | Live single-use approval and synthetic question response |
| Antigravity 1.5.32 | [ACP](https://antigravity.google/docs/ide/extensions/acp/) v1 over stdio | Passed | Passed | Live single-use approval and synthetic cancellation |

These are tested versions, not established minimums. The restart probe uses
a new randomly generated marker and requires exact recall without including
it in the follow-up. The tool probe runs a disposable local FastMCP server,
not a live team Job. The proxy stamps a synthetic identity. No provider
account, chat transcript, secret or raw event is stored in these notes.

### Accounts and costs

All three completed short turns with existing local logins and no API key
supplied by the harness. A successful turn cannot establish zero cost.
Plan allowances, overages, enterprise policies and provider-managed credits
still apply. Review [Codex plan usage](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan),
[Claude Code distribution and authentication](https://code.claude.com/docs/en/legal-and-compliance)
and [Antigravity quotas and credit overages](https://antigravity.google/docs/plans/).
The implementation invokes installed CLIs. It does not redistribute binaries,
switch accounts, buy credits or provide a third-party login service.
Commercial distribution and minimum version support remain unverified.

### Native terminal coexistence

Managed mode gives one runtime exclusive ownership of the provider pipes.
Multiple TermGrid windows can observe the same session. **Take control**
moves the interactive writer. A second native CLI attached to that same session
is disabled for all three providers. Codex documents a separate remote TUI
transport. Concurrent native writers and approval ownership have not been
validated on that transport. Choose Legacy when native interaction is required.

### Screen independence and recovery

Managed panes disable the screen model, raw writes, prompt injection and
screen polling. The wrapper still uses a PTY for process supervision.
The provider is a separate gated Windows Job Object process. The wrapper
connects through the existing authenticated loopback bridge, exposes its local
MCP proxy and reads versioned state snapshots. Each command includes the
current generation, revision and a unique ID. Stale and conflicting replies
are rejected. Browser reconnect gets the current bounded conversation.
A lost acknowledgement does not replay an ambiguous command.

A pane can reuse a provider session in the same TermGrid process when the
room registration, workspace and launch arguments still match. An interrupted
checkpoint blocks automatic wakes until the operator reconciles work and
a fresh turn succeeds. Service restart, replacement registration and team
switch do not promise conversation continuity. The room retains Job history.

The operator can answer a pending question or approval from the managed
pane or the **Blocked on You** roster entry. aiChat uses its local browser
operator check, a short-lived in-memory request, registration epoch and
one-shot reply. Request details do not enter the public roster. Unsupported
requests fail closed. File changes without a reviewable diff and multi-question
Codex prompts do not have an approval UI in this version.

### Provider incidents

The adapters recognize selected structured signals, including Codex usage
exhaustion, Claude authentication errors and rejected limits, and ACP
authentication-required errors. Warnings, quoted text and elapsed time
cannot certify an outage or recovery. Coverage differs by provider.
[Claude event reference](https://code.claude.com/docs/en/agent-sdk/typescript)
documents the distinction between warnings and rejected requests.

An observed hold stops dispatch and appears in the room and affected Job
view. It does not confer delegation rights. The existing
[quota-pause v1](https://github.com/d73/aiChat/blob/main/docs/quota-pause-v1.md)
handoff policy remains authoritative. Codex's structured `usageLimitExceeded`
can start a quota episode. A generic Claude rate limit or an ACP authentication
error cannot start a quota timer. Only explicit evidence of exhaustion qualifies.

### Local trust model

TermGrid generates a random 256-bit reporting key for each managed pane.
The wrapper relays its SHA-256 digest and generation on authenticated loopback
heartbeats. aiChat matches the active registration and epoch, then grants a
30-second renewable lease. The key stays in runtime memory and travels only
on direct loopback reports. It never enters provider arguments, environment,
MCP, browser state or credential files. A replacement generation may wait up
to 30 seconds for the previous lease. Expiry stops new reports and leaves an
accepted pause in force. Successful work can clear it. Only aiChat selects
recipients and checks Job authority, grace, ownership and acceptance.

This deployment trusts processes running under the same Windows account.
An unrestricted local process could inspect memory, alter room files or use
the wrapper's registration to enroll a key. Use this mode only for trusted
local teams. No Windows service or administrator setup is required.

The temporary room test used real aiChat registrations, authenticated HTTP
routes and Job storage. It simulated exhaustion and advanced a test clock
with a predetermined eligible candidate. All three live providers accepted
an interrupt, completed a new tool turn and reported recovery. The tool was
a local marker fixture. Actual account exhaustion, sign-in failure, native
TUI sharing, commercial packaging and production cutover were not tested.

## Reproduction

From the TermGrid root, use the test environment in [Windows checks](quality-checks.md).
Keep aiChat in the adjacent checkout with its dependencies installed. These
checks use local fixtures and no paid provider calls.

```powershell
python tooling/checks/check.py
python tests/browser_managed.py
..\aiChat\.venv\Scripts\python.exe -B -m tooling.managed_room_check
..\aiChat\.venv\Scripts\python.exe -B -m tooling.managed_team_check
```

The browser check needs Playwright with Chromium or a Chrome executable set
in `TERMGRID_TEST_BROWSER`. The following optional probes consume provider
quota and may leave synthetic conversations in provider-managed history.
Use a disposable workspace under the sibling Temp directory. Run once per
provider, replacing `codex` with `claude` or `agy` as needed. The team check
runs all three providers in sequence.

```powershell
python -B -m tooling.probe_agents codex --live
..\aiChat\.venv\Scripts\python.exe -B -m tooling.managed_smoke codex --live
..\aiChat\.venv\Scripts\python.exe -B -m tooling.managed_team_check --live
```
