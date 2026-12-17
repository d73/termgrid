# TermGrid Documentation

## Vision and architecture

- [Product vision](vision.md) — The unified TermGrid + aiChat workspace, three-part management model, and roadmap.
- [Roadmap to Version 1.0](roadmap.md) — Phased plan from today's foundation to the commercial v1.0 Windows release.
- [Technical architecture](architecture.md) — Current runtime, team switching, and proposed unified workspace responsibilities.
- [Agent Runtime and presence](agent-presence.md) — Session protocols, adapters, chat actions and recovery rules for #206.
- [Managed agents on Windows](managed-agents.md) — Verified CLI versions, rollout, rollback and remaining limits.
- [Managed agent code review](managed-agent-review.md) — Seven review passes, fixes, open risks and verification.
- [Diagrams](diagrams/unified.svg) — Visuals for [runtime](diagrams/runtime.svg), [team switching](diagrams/switch.svg), and the [proposed unified workspace](diagrams/unified.svg).

## User and configuration guides

- [Team directory and activation](team-directory.md) — Hiring/building a team, reporting lines, project linking, switching, and retiring agents.
- [Configuration reference](readme-config.md) — Canonical JSONC reference for layouts, catalogs, pane recipes, variables, and validation.
- [Building the portable archive](portable-build.md) — Packaging and verifying the Windows x64 portable ZIP.

## Operations and internals

- [Profile automation design](automation.md) — Proposed Python handlers, manual override, recovery and pilot plan.

- [TurboDev and DeepClean workflow](operating-modes.md) — Fast TurboDev delivery, DeepClean verification and Away triggers.
- [Windows quality checks](quality-checks.md) — Static checks, failure recovery, endurance, release gates and local support reports.

- [Operations, runtime, and internals](operations.md) — Service locking, instruction sync, diagnostics, recovery API, UAC panes, PTY bridge, and running tests.
- [Error codes](ERRORS.md) — Client error codes and next steps.
- [Third-party components](THIRD_PARTY.md) — Bundled and optional dependency licenses.

## Archived and point-in-time documents

- [Original design draft (`SPEC.md`)](archive/SPEC.md) — Historical v1 terminal-grid spec.
- [Team onboarding baseline](archive/onboarding-baseline.md) — Point-in-time Phase 1 loader snapshot.
- [Configuration and data storage pilot](archive/config-storage.md) — Internal configuration-migration proposal.
- [Personal configuration migration runbook](archive/config-migration-runbook.md) — Internal migration checklist.
