# Managed agents on Windows

Implementation and verification notes for [#206](https://github.com/d73/termgrid/issues/206).
The [architecture proposal](agent-presence.md) describes the full target.
Every TermGrid agent runs through the managed protocol. Shell panes keep their PTYs.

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
2. Stop the team after outstanding work finishes. Back up the team directory
   and profiles together. Remove the per-agent runtime field from existing
   directory entries. Use the provider alone, for example `{"ai":"claude"}`.
   Regenerate profiles with the updated templates. The catalog derives the
   provider from the wrapper command and rejects incompatible bridges.
3. Start the team, confirm identities and workspace permissions, then check
   a pane message and a room mention. A failed connection must never result
   in a second provider process or a replay of an outstanding prompt.
4. To recover, stop the team and check for remaining processes. Restore the
   matching application versions and saved profiles together. The operator
   owns the backup and can remove it after verifying the upgrade.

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

### Follow-up messages

While an agent works, use **Queue** to add up to ten follow-ups of
65,536 UTF-8 bytes each. **Ctrl+Enter** uses the primary action selected
in Settings under **While agent is working**. The default is **Queue**.
With **Steer** selected, the shortcut sends the message into the current
turn on supported panes. Other panes still queue it. A successful turn starts the next
message in order. Interrupts, errors and provider incidents pause the queue.
**Send next** resumes it. **Edit** removes an item and returns it to the
composer. Queue it again to append it at the end.

The managed session keeps these messages in memory. Connected pane viewers
see the same queue, and only the input owner can change it. Reloading the
browser or taking control preserves the queue. Human aiChat mentions use the last input owner's setting (Queue by default).
The wrapper delivers message text with its channel or Job context. It can
append a follow-up but cannot inspect, edit or clear the queue. Agent wakes
wait for an idle pane with an empty queue.
A provider disconnect stops dispatch. Ending or replacing the session
discards its queue. No follow-ups are saved to disk or replayed on restart.

### Session ownership

One host owns the provider pipes. Multiple TermGrid windows can observe the
same session. **Take control** moves the interactive writer.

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
