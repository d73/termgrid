# TermGrid architecture

TermGrid runs on Windows. A local Python service owns the terminal processes.
The browser displays them, and a separate aiChat installation provides chat
for agents that use its wrappers. The first two diagrams describe the current
implementation. The [final diagram](#proposed-unified-workspace) sketches the
long-term product direction.

## Runtime today

![The launcher and browser connect to the TermGrid service on loopback. The service manages shell and AI panes. AI wrappers also connect to aiChat.](diagrams/runtime.svg)

### Follow a terminal session

1. **Open a layout.** The [launcher](../backend/launcher.py) checks for an
   existing instance and opens one Chrome tab per workspace on a
   temporary, read-only loopback splash server (`StartupWindow`) serving
   [startup.html](../static/startup.html) and [startup.js](../static/startup.js).
   While the splash screen polls `/snapshot` for stage progress (`rules`,
   `chatroom`, `sync`, `service`), the [service](../backend/service.py) takes
   the installation lock, loads the selected layout, runs any `startup_cmd`,
   reports progress via `ServiceStartupEvents` in
   [control.py](../backend/control.py), and binds its loopback socket. Once
   ready, each splash navigates its tab to the live service URL with a workspace
   ID. The launcher waits for each tab to receive the final snapshot up to the
   startup timeout. On failure the splash displays the reason.
   Tabs use Web Locks to guard against duplicate attachments. A BroadcastChannel
   tells sibling tabs to fetch fresh settings after layout changes. The service
   still checks revisions on writes. Team Builder keeps its standalone app window.
   The browser window can also reconnect to an already-running service.
2. **Connect the browser.** The [browser transport](../static/transport.js)
   reads the layout and session token from `GET /api/bootstrap`. It requests
   a single-use ticket for each [WebSocket](../backend/api/ws_routes.py).
   Presence and terminal traffic use separate connections. The control CLI
   uses a private control token for operations such as stopping a profile.
3. **Run a command.** A [pane](../backend/panes.py) represents a terminal
   position and its configuration. Each launch gets a [pane session](../backend/pane_session.py)
   with its own process, Windows job, reader and bounded output history.
   A restart can reuse the pane ID while replacing the session generation.
4. **Deliver input and output.** [Terminal connections](../backend/terminal_session.py)
   replay recent output, then stream live bytes. One client owns keyboard
   input at a time. For a chat-enabled pane, the aiChat wrapper can also use
   an authenticated [local bridge](../backend/bridge.py) to deliver a prompt.
   A successful write confirms input delivery only. The agent still has to
   do the work and report the outcome.

The browser talks to TermGrid locally. Agent CLIs can contact external providers
under their own credentials and permissions. A plain shell needs neither an AI
provider nor aiChat.

### What persists

| Scope | Where it lives | What survives |
| --- | --- | --- |
| Team | `config/teams.jsonc` | Named agents, membership, reporting lines, approved text and project links |
| Generated profile | `config/teams/<team>/` | Launch layout, catalog and member Markdown derived from the team |
| Agent | Persistent working folder | Agent files and published instructions across launches |
| Layout | `config/state/<profile>/` | Saved view selections. |
| Runtime | `logs/runtime/<profile>/` | Browser storage, locks and temporary control records. |
| Terminal session | Service memory | Recent output for reconnects while that session exists |

See [configuration precedence](readme-config.md) and the [team guide](team-directory.md)
for file formats, editing and recovery.

## Switching teams

Only one service runs per installation. A team switch keeps that service and
its browser port, while replacing the active layout and its terminal sessions.
**Beta can pass preflight while Alpha is running. Beta cannot start until
every Alpha terminal has exited.**

![Check Beta, confirm Alpha's sessions, disconnect Alpha and verify exit. Only then start Beta and reconnect the browser. Failure paths appear on the right.](diagrams/switch.svg)

The [transition handler](../backend/team_sessions.py) returns a review of the
outgoing sessions. Confirmation repeats the checks against the current
directory revision, session generations and optional project access. If
anything relevant changed, the user gets another chance to review.

The [lifecycle](../backend/lifecycle.py) blocks new starts during shutdown.
The [application cleanup](../backend/app_factory.py) requests graceful
shutdown, stops remaining panes and verifies process exit. The service releases
the outgoing team's [lease](../backend/team_activation.py) and profile lock
before activating the next layout. The browser then receives a fresh session
token. If an incoming launch fails during startup, TermGrid tries to return to
the empty default layout and display the error.

**A service crash and a clean team shutdown are different events.** Windows
releases the [installation lock](../backend/instance_lock.py) when its owner
exits. The recorded PID can remain on disk. A leftover active-team marker
requires [checking that the previous sessions stopped](team-directory.md#managed-launch-boundary)
before another team can take over.

## Proposed unified workspace

The [product vision](vision.md) brings TermGrid and aiChat together into one
bundled application: the **chatroom is the primary view** where the manager
directs work, while **TermGrid terminals sit in the background** as each
worker's workstation—available on demand when inspection or intervention is
needed. This diagram shows proposed responsibilities without prescribing a
particular deployment or process split.

![A manager uses a shared workspace. The team directory, aiChat coordination and TermGrid execution link to one durable work record.](diagrams/unified.svg)

The key design choice is to give a **piece of work its own identity**.
In the [invoice example](vision.md#a-day-in-the-proposed-workspace), the
reviewer might restart a terminal three times. The original request, failing
test, patch, review and decision to hold the release should still be linked.

| Responsibility | What it would own |
| --- | --- |
| Team directory | Who can take the work, who reports to whom and which working agreement applies |
| aiChat coordination | The request, discussion, delegation, handoffs and escalation to the manager |
| TermGrid execution | Which agent session ran a command, where it ran and how to inspect its output |
| Shared work record | The accountable owner, acceptance criteria, evidence links, review status and human decisions |

For example, the manager could open a failed check from the thread and inspect
the relevant terminal if it is still live. After it closes, a saved test report
could still explain the failure. Keeping that evidence would require explicit
storage beyond today's in-memory terminal history.

The unified workspace should respect existing project access and provider
permissions. Assigning work in a conversation should never silently grant
access to another folder or authorize a release.
