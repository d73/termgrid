# Roadmap to Version 1.0

This roadmap outlines the path from TermGrid's current foundation to **Version 1.0** of the unified, rebranded Windows desktop product—and subsequent cross-platform expansion. See [Product vision](vision.md) for the product model and [Technical architecture](architecture.md) for system responsibilities.

## Phase 0: Today (Foundation)

- **What exists:** TermGrid's local terminal grid, Team Directory & onboarding wizard, reporting lines, per-agent workspace and instruction sync, portable ZIP builder, and separate `aiChat` via wrappers and an experimental PTY bridge.
- **Goal:** Keep this as a working testbed while building the shared state and integration layer.

## Phase 1: Reliable Agent Engine & Shared Work Records

*Make agent execution predictable before merging the UIs, so background agents do not silently stall or collide.*

1. **Build a protocol-driven Agent Runtime ([#206](https://github.com/d73/termgrid/issues/206)).** Manage Codex, Claude Code and Antigravity through structured commands and events. Keep traditional terminals available and derive agent presence from verified session and Job facts. See the [runtime and presence spec](agent-presence.md).
2. **Introduce Shared Work Records:** Give each task a durable ID linking the original request, assigned owner, chat thread, code diff, test output, and human decisions—surviving terminal restarts.
3. **Automate per-agent Git worktrees & guided merge-back ([#207](https://github.com/d73/termgrid/issues/207)):** Ensure parallel agents never overwrite each other's files and give the user a one-click **Review & Merge** flow when work completes.

**Exit criterion:** You can assign a multi-agent task, restart a terminal mid-task, and still see accurate status, diffs, and work history without inspecting raw consoles.

## Phase 2: One App — Chatroom First, Terminals on Demand

*Unite `TermGrid` and `aiChat` into a single tightly coupled application and invert the UI.*

1. **Single process & lifecycle:** Embed `aiChat` and `TermGrid` in one desktop/web shell with one launcher and one backend—eliminating separate scripts, wrappers, and manual port/config wiring.
2. **Make the Chatroom the main view:**
   - **"Needs You" inbox / Decision Cards ([#204](https://github.com/d73/termgrid/issues/204))** for pending approvals and tradeoffs.
   - **"While you were away" standup digest ([#205](https://github.com/d73/termgrid/issues/205))** summarizing completed work, active tasks, and blockers.
   - **Global "Pause Team / Stop All" control ([#211](https://github.com/d73/termgrid/issues/211))** as an instant brake pedal.
3. **Make Terminals a background "desk" view ([#209](https://github.com/d73/termgrid/issues/209)):** Clicking an agent, blocker, or failed test opens their live terminal alongside a plain-English diff summary and live app preview.
4. **Upgrade the Onboarding ("Hiring") Wizard ([#208](https://github.com/d73/termgrid/issues/208)):** Add ready-to-hire team templates (*Solo Founder Squad*, *Bug Fix & QA Pair*, etc.) so users can start in under two minutes.

**Exit criterion:** You can run a full feature from request → review → merge while staying in the chatroom 90%+ of the time.

## Phase 3: Turnkey `.exe` Installer & Non-Technical Onboarding

*Make the drop-in experience real on a clean Windows PC.*

1. **Single `.exe` installer with bundled runtimes ([#210](https://github.com/d73/termgrid/issues/210)):** Bundle Python, Node, and required runtime dependencies inside the app's isolated environment—zero manual developer toolchain setup.
2. **Guided CLI Preflight:** Walk users step-by-step through installing and signing into their existing Claude, Codex, or Gemini subscriptions, with a clear green/red readiness checklist.
3. **Crash recovery, auto-updates & license hygiene:** Provide clean error recovery, automatic update checks, and commercial-safe third-party packaging (e.g., keeping optional LGPL `pyte` cleanly separated).
4. **3–5 user dogfood tests:** Watch target users—especially non-technical builders—go from `.exe` download to their first completed task without hand-holding, and fix every point of friction.

**Exit criterion:** A fresh Windows 11 machine with no dev tools installed can run the `.exe`, sign into an AI CLI, hire a team, and ship a working change.

## Phase 4: Commercial Readiness & Version 1.0 Launch

1. **Rebrand & polish:** Final product name, app icon, landing page, and a short demo (*hire a team → assign outcome in Slack → inspect a desk only when needed*).
2. **Licensing & billing:** Lightweight license-key activation or subscription gating (with an offline-friendly grace period appropriate for a local desktop app).
3. **v1.0 Release (Windows):** Ship to early adopters and paid users; iterate on onboarding conversion and provider reliability.

## Post-1.0

- **macOS port**, followed by **Linux**.
