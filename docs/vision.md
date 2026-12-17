# One workspace for managing AI engineering teams

The long-term goal is to tightly couple **TermGrid** and **aiChat** into one unified, rebranded local desktop app that **anyone who has managed a remote software engineering team can intuitively operate**.

It is designed for solo developers, tech leads, and builders with ideas who want a drop-in team workspace without assembling complex agent frameworks. You bring your own AI subscriptions or API keys (Claude, Codex, Gemini, and others), hire your team, and manage outcomes the same way you would lead a remote engineering team through Slack.

## How the pieces map to a real team

| Product layer | Human team equivalent | Your role as manager |
| --- | --- | --- |
| **Onboarding wizard** | **Hiring & org design** | Choose each agent's role, reporting line, and working agreement before work begins. |
| **Chatroom (`aiChat`)** | **Slack & conference rooms** | **Your main view.** Set outcomes, review progress, discuss tradeoffs, and resolve escalations. |
| **Terminals (`TermGrid`)** | **Each worker's desk & computer** | **A secondary view in the background.** Most of the time you don't micromanage individuals—you step over to a terminal only when you want to inspect or unblock someone. |

Today, `TermGrid` and `aiChat` are loosely coupled tools. In the unified product, the **chatroom is the main view** and **individual terminals sit one click away** as an on-demand view, all backed by a shared record of work.

## A day in the proposed workspace

First, you hire a small team in the onboarding wizard: Maya as lead, Lee as developer, and Sam as reviewer, with Lee and Sam reporting to Maya.

Before a meeting, you post one request in the team's release channel:

> **You** · @Maya, customers are getting duplicate invoices when they retry a
> payment. Please fix it for Friday. Keep the public API unchanged. I want a
> failing test first and an independent review before we ship.

Maya takes ownership and coordinates the work in the thread while Lee and Sam's terminals run quietly in the background. You don't have to watch their screens or copy-paste messages between consoles.

> **Maya** · @Lee, reproduce the retry and fix it. @Sam, check concurrent
> requests independently. I'll review the release risk.
>
> **Lee** · Reproduced it. The second request arrives before the first one
> finishes. I've linked the failing test and the patch.
>
> **Sam** · Sequential retries pass. Two simultaneous requests still create
> two records. I've added the failing case to the review.
>
> **Maya** · We can fix both cases with a database constraint. Existing
> duplicates would need cleanup first. @You, should we include that cleanup
> in Friday's release or hold the release?

When you return, the decision is visible alongside the evidence. If you want to see *why* Sam's concurrent test failed, you click through to Sam's terminal or test run—walking over to their desk only when needed. Suppose you decide to hold the release and ask for a migration plan. That decision stays attached to the work even if a terminal restarts or a different reviewer takes over.

The team should be able to report **patch reviewed, release on hold**. A green test run and permission to ship are separate decisions.

## What the product should make easy

| Management question | What the workspace should show |
| --- | --- |
| Who owns this? | One accountable lead, the people doing the work, and the reviewer. |
| What changed while I was away? | A short update with links to the thread, changes, and test runs. |
| Where am I needed? | Blockers and approval requests, each with the options and consequences. |
| Can I trust the result? | The acceptance criteria, independent review, failed checks, and remaining risks. |
| What happens when the team changes? | An explicit handoff of open work and updated responsibilities that preserve the team's existing agreement. |

A quiet terminal could mean an agent is waiting for a decision, has finished, or has lost its connection. Rather than forcing you to guess from raw terminal output, the unified workspace should give agents an explicit way to report state and link their work.

## Packaging, isolation, and setup

- **Single `.exe` install with bundled runtimes:** The unified Windows product installs from an `.exe` with prerequisites (such as Python and Node) bundled inside the app's own isolated environment—no manual developer toolchain setup required.
- **Guided CLI onboarding (BYO AI):** Users bring their existing AI subscriptions (Claude, Codex, Gemini, and others), and the setup flow walks them through installing and signing into those provider CLIs.
- **Per-agent workspace isolation:** TermGrid enforces separate workspaces per AI type and per agent, each with its own instruction file (`AGENTS.md`, `CLAUDE.md`, or `GEMINI.md`), Git worktree, and scratch/temp space so parallel agents do not overwrite each other's work.

## Roadmap: from today to the unified product

1. **Today (Workstation & hiring foundation):** TermGrid provides the local terminal grid, [Team Directory & onboarding wizard](team-directory.md), reporting lines, instruction sync, and project access controls. `aiChat` runs separately, and terminal-based prompt injection / screen parsing act as interim bridges.
2. **Next (Shared work records & explicit state):** Give each piece of work a durable identity linking requests, owners, code changes, test evidence, and human decisions—surviving terminal restarts and replacing terminal-silence guesswork with explicit agent states.
3. **Unified product (Bundled, cross-platform):** Package TermGrid and `aiChat` into one tightly coupled, rebranded local desktop application where the chatroom is the primary interface and individual terminals are an on-demand background view—starting on Windows, then expanding to macOS and Linux.

See the [Roadmap to Version 1.0](roadmap.md) for the phased plan to ship this, and the [technical architecture](architecture.md#proposed-unified-workspace) for how these responsibilities fit together.
