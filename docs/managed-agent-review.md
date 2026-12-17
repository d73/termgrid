# Managed agents review

Review of the combined TermGrid and aiChat working trees before the production pilot, December 16, 2026. Locations refer to the reviewed files after edits. Paths starting with `aiChat/` refer to the adjacent repository. Other paths start at the TermGrid root.

**Recommendation** Keep the rollout opt-in. The notification race was fixed after review. The current Job record determines ownership. Old notifications do not block rollout.

## 1. Layout and architecture

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `backend/panes.py:351`, `static/app.js:528` | Managed wrappers still populated terminal scrollback and sent PTY bytes behind the conversation. Hidden terminal input and focus callbacks could compete with the visible controls. | Fixed. Suppress wrapper output at publication and register terminal input handlers only for legacy panes. Keep the PTY for process supervision. |
| Important | `backend/bridge.py:111`, `backend/agent_runtime/host.py:74` | A second serializer in the bridge could expose an obsolete request during an interrupt or send browser conversation data to the wrapper. | Fixed. The host builds the wrapper projection from the public snapshot, with at most one actionable request and a quota digest. |
| Nit | `backend/agent_runtime/host.py:12` | Importing the runtime host pulls in pane code for one queue helper. A future top-level import of the host from panes would close the dependency loop. | No active import cycle found. Move the helper to the existing session infrastructure when another consumer needs it. |

## 2. Repetition and reuse

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `aiChat/aichat/wrappers/managed.py:68` | Separately constructed wake and answer commands could diverge on generation, revision or command ID after a protocol change. | Fixed. Both use the same command builder and retain separate result policies for uncertain delivery. |
| Nit | `static/managed.js:2`, `aiChat/aichat/wrappers/managed.py:47`, `aiChat/aichat/server/mcp_bridge.py:62` | A new incident label in one application can be rejected by the other or displayed as a generic rate limit. | Add shared test vectors for state precedence and supported labels before adding another incident type. Keep the independent deployment boundaries. |

## 3. Object-oriented design

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `backend/agent_runtime/quota.py:10`, `backend/quota_pause.py:70` | Managed reporting inherited a file-based send method with a null credential path. A caller using the inherited method would fail at runtime. | Fixed. Both credential owners share only the loopback endpoint and acknowledgement parser. File reads remain on the file reporter. |
| Nit | `aiChat/aichat/server/web_routes/identity.py:48` | The identity handler also owns expiring request claims. Adding a second consumer could bypass its cleanup and one-answer rules. | Retain the single event-loop owner for this release. Extract a request store before adding another transport or worker process. |

## 4. Overall quality after structural changes

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `backend/agent_runtime/session.py:156` | At 4,096 accepted commands a session permanently refused new work, including interrupts and answers. | Fixed. Evict the oldest digest at capacity. Every accepted command advances the revision, so an evicted packet remains stale. Covered at `tests/test_agent_runtime.py:48`. |
| Important | `backend/agent_runtime/host.py:65`, `backend/agent_runtime/host.py:141` | A late provider callback after a pane restart could publish an old snapshot or overwrite the new recovery checkpoint. | Fixed. Check the pane generation before event delivery, publication and checkpoint writes. Covered at `tests/test_agent_runtime.py:238`. |
| Nit | `static/managed.js:101` | Rebuilding the entire transcript on each delta can disturb text selection on long responses. | Keep the bounded transcript for now. Profile sustained streaming and patch only the changed line if selection or rendering suffers. |

## 5. Risk checks

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `tooling/managed_smoke.py:21` | Matching two words in an approval description could approve an unrelated command containing those words during a paid test. | Fixed. Match the exact Claude tool and empty input or the exact ACP server, tool and empty argument object. Refuse other shapes. Verified with live tool calls. |
| Important | `backend/agent_runtime/adapters.py:370` | A Claude question with multiple answers could fall through to a generic permission grant. | Fixed. Deny unsupported question shapes and multi-select requests. The supported single question has a dedicated input route. |
| Important | `aiChat/aichat/wrappers/wrapper.py:798` | Following a registration conflict, a running agent could gain a fresh MCP identity while retaining its previous conversation. | Fixed. Invalidate the managed identity on conflict and exit the managed loop. Legacy refresh remains available. |
| Important | `aiChat/aichat/wrappers/managed.py:15` | After a response timeout, the next caller could consume a late acknowledgement on the same socket. | Fixed. Retire the connection under its exchange lock, invalidate freshness and refuse further sends. See `aiChat/tests/test_managed_runtime.py:78`. |
| Important | `aiChat/aichat/server/web_routes/identity.py:72` | Losing the HTTP response carrying an operator answer left the claim locked with no answer to deliver. | Fixed. Retain the answer while the identical request is advertised. The runtime consumes its ID once. A changed request, registration or expiry invalidates the claim. |
| Important | `aiChat/aichat/server/agents.py:121`, `aiChat/aichat/server/agents.py:351` | A normal assignment invitation could remain queued after a manual reassignment and prompt the former worker. | Fixed. Invitations carry assignment ID and Job version. Check pending state, identity, channel and version at dequeue and managed dispatch. Job commits use the same lock. Reviewer mentions retain their own queue key. |
| Important | `backend/pane_catalog.py:591` | An elevated managed recipe could enter a shell launch path that does not establish the managed bridge. | Fixed. Reject the combination and validate the resolved provider before launch. Existing team JSONC defaults to legacy when runtime is absent. |
| Pre-existing | `aiChat/aichat/wrappers/wrapper.py:479`, `aiChat/aichat/wrappers/wrapper.py:945` | An exception in the outer polling loops can look like inactivity. | Add rate-limited diagnostics containing the operation and exception class only. Preserve uncertainty after partial delivery. Avoid printing prompts, headers and tokens. |
| Nit | `backend/agent_runtime/transport.py:23`, `backend/agent_runtime/transport.py:101` | A provider installed only as a shell shim cannot launch through the Windows executable gate. | Keep the absolute executable check and Job Object cleanup. Add a preflight diagnostic for shim-only installations. Do not route through a command shell. |

Provider text uses DOM text nodes in `static/managed.js:17` and `aiChat/static/presence-ui.js:195`. The dialog removes itself on close. Managed controls are scoped to the pane and the socket callbacks check the connection generation. No new recurring browser timer was found. Same-user Windows process access remains an accepted trust assumption. A digest and lease cannot protect against deliberate tampering by unrestricted code running under that account.

## 6. Bugs, legacy paths, tests and dependencies

| Severity | File and line | Failure scenario | Fix or disposition |
|---|---|---|---|
| Important | `aiChat/aichat/wrappers/wrapper.py:366`, `aiChat/aichat/wrappers/wrapper.py:453` | A missing readiness or identity callback could throw inside the queue loop and leave work unprocessed without explanation. | Fixed. Check callback availability before consuming or dispatching a managed wake. |
| Important | `.github/workflows/windows.yml:50` | The managed browser test could pass locally and never run in CI. | Fixed. Pin the tested Playwright version and run the managed browser test after checking the previous command's exit status. |
| Pre-existing | `aiChat/tests/test_session_choices.py:46`, `aiChat/tests/test_mention_recovery.py:110`, `aiChat/tests/test_session_participant_identity.py:75` | Mock request headers caused an exception while checking the browser origin. | Fixed the fixtures to supply empty headers and no browser client. No operator authorization was bypassed. |
| Pre-existing | `aiChat/tests/test_job_wait_targets.py:160`, `aiChat/tests/test_server_startup_logging.py:64` | The wrapped ASGI app no longer exposed the title used by a failure hook. Incomplete launcher configuration failed before the intended test. | Target the reserved web port, supply the required MCP port and dependency stub, and assert the current error text. |
| Pre-existing | `aiChat/tests/test_python_reuse_contracts.py:26`, `aiChat/tests/reply_identity_smoke.js:45` | A moved import broke the platform mock. A stale JS extraction boundary evaluated unrelated browser history code in Node. | Patch the platform module directly and extract only the sender functions under test. |
| Pre-existing | `aiChat/tests/test_schedules.py:75`, `aiChat/tests/test_server_runtime.py:94` | Expected results omitted the audit event and the quota permission flag. | Assert both new outputs alongside the original expectations. |
| Pre-existing | `aiChat/aichat/server/app.py:196`, `aiChat/aichat/server/mcp_bridge.py:364` | Optional application dependencies and implicit control-flow assumptions prevent a clean broad Pyright run. | **Open.** Separate initialization from ready-state dependencies and narrow optional values at their use sites. This spans unrelated services. Keep the errors visible and avoid broad suppressions. |
| Nit | `aiChat/requirements.txt:1`, `.github/workflows/windows.yml:71` | Fresh environments can resolve different transitive versions and audit tooling. | Generate a tested deployment lock for aiChat and pin the audit tool separately. The review found no new unused runtime package. |

The legacy terminal path is still required for ordinary shells and rollback. The file-based quota producer also has existing callers and tests. The architecture proposal describes a separate presence endpoint, while the implemented runtime uses authenticated heartbeat snapshots. See [managed rollout limits](managed-agents.md).

## 7. Prioritized hardening list

| Priority and severity | Location | Failure to prevent and next check |
|---|---|---|
| 1 · Important | `aiChat/aichat/server/agents.py:121` | Fixed and tested. Queue for A, reassign to B before delivery, verify A receives no stale invitation, B receives one and a legitimate reviewer mention still arrives. |
| 2 · Important | `aiChat/aichat/wrappers/managed.py:15`, `backend/agent_runtime/host.py:65` | Keep the fixed timeout, stale-generation and permission cases in regression coverage. Add a process-level registration-conflict test proving the old provider cannot acquire the new proxy identity. |
| 3 · Pre-existing | `aiChat/aichat/wrappers/wrapper.py:945`, `aiChat/aichat/server/app.py:196` | Make polling errors observable, then address the remaining type diagnostics by subsystem. Exercise an unavailable registry and malformed heartbeat without exposing private data. |
| 4 · Nit | `backend/pane_catalog.py:591`, `.github/workflows/windows.yml:50` | Keep Windows Python 3.12 and 3.13 checks. Add an elevated-recipe rejection case and run both repositories together in a disposable integration job. |
| 5 · Nit | `static/managed.js:101`, `aiChat/requirements.txt:1` | Measure long-output rendering and validate a reproducible dependency lock before packaging. |

## Verification

Before the fix, the ordinary invitation check reproduced one delivery to A's callback after the stored assignee changed to B. It did not grant A permission to mutate the Job. Follow-up tests in `aiChat/tests/test_job_assignment_mcp.py` now exercise the real invitation producer, replacement instructions, reassignment after dequeue and a concurrent write inside managed delivery. The original review results follow.

| Check | Result |
|---|---|
| TermGrid Windows Python 3.13 | 452 tests run, 30 skipped, zero failures. All 58 JavaScript tests passed. |
| Isolated Windows desktop | 25 passed across ConPTY, server integration, shells, startup progress and profile isolation. |
| TermGrid static checks | Ruff and ESLint passed. Pyright passed with both Python 3.12 and 3.13 targets. Only 3.13 was installed for runtime tests. |
| aiChat | 1,278 tests run in a disposable copy, 16 skipped, zero failures. All 25 changed and new files matched the reviewed checkout by SHA-256. |
| aiChat type comparison | 161 diagnostics on the original files, 137 on the reviewed set including the new wrapper. No new diagnostic by filename and message. The remaining 113 in app.py and 24 in mcp_bridge.py keep the broad check red. |
| Integration | Headless Chrome, simulated assignment and approval, cancellation, reconnect, recovery and simulated quota transfer passed. Live Codex, Claude and Agy marker probes passed with the tightened fixture checks. No production team was switched. |
