# Emergency stop

Click **EMERGENCY STOP** or press Esc five times within two seconds. Key repeat does not count. The visibility switch hides the button only. In TermGrid it is in Settings → Behavior. In a standalone aiChat window it is beside Attention highlights. The preference is local to that browser origin. Embedded aiChat accepts the shortcut and leaves the controls to TermGrid.

**Resume Team** releases pending prompts and enables wakeups. Interrupted prompts are not sent again. Check for partial edits and outstanding external work before resuming. The stop notice is local. It does not enqueue another model turn.

## Scope and deployment

Deploy matching aiChat and TermGrid versions and restart their services and agent wrappers together. Reload open pages. A browser reload alone cannot update the wrappers. Clients sharing the same Windows account and local aiChat port share a stop. TermGrid takes the room ports from its connected managed bridges. Standalone aiChat takes the port from its server configuration. A stop applies to every updated local agent in those rooms, including agents in other windows. Separate profiles sharing one room are not isolated.

The operator endpoints write a per-room SQLite record in the user's local application data under `aiChat/emergency/room-PORT.sqlite3`. A fresh stop replaces the episode ID. Resume must match that ID. No transcript, prompt or credential is stored there. The Windows account is the trust boundary. A process with write access to this account's files can alter the stop state. The banner reports the room stop state and does not certify that every external process has exited.

## Interrupted work

TermGrid sends ACP cancellation and records the notice in each managed conversation. It closes the Windows Job Object containing the provider and its descendants, keeping the wrapper and unsent follow-ups. Resume starts the provider and loads the prior session when supported. Provider errors and unrelated permission or quota holds still need attention.

Standalone Windows wrappers attempt console Escape and terminate their private provider job. Standalone CLI restarts can lose context. Unix wrappers close their tmux session. Detached Unix processes may survive. API wrappers suppress late replies but cannot recall a request already sent to an external service. Unmanaged shells, agents on other machines, and independently hosted services are outside this control.

## Regression checks

Run the emergency unit and headless browser tests in both projects with disposable fixtures. Never exercise the stop against a working room for a smoke test. Keep both copies of the room protocol compatible.
