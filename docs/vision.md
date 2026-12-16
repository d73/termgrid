# One workspace for managing AI engineering teams

The long-term goal is to bring TermGrid and aiChat together so you can manage
AI agents the way an engineering manager leads a remote team through Slack.
You set priorities, give people responsibility for outcomes and stay available
for decisions. The team coordinates the details in a shared conversation.

TermGrid gives each agent a place to work. aiChat gives the team a place to
talk. Bringing them together should let you follow a decision from the original
request to the exact change and the evidence that it works.

## A day in the proposed workspace

Imagine you manage a team with Maya as lead, Lee as developer and Sam as
reviewer. You post one request in the team's release channel before a meeting.

> **You** · @Maya, customers are getting duplicate invoices when they retry a
> payment. Please fix it for Friday. Keep the public API unchanged. I want a
> failing test first and an independent review before we ship.

Maya takes ownership and organizes the work in the thread. Lee and Sam can
coordinate directly. You don't need to copy messages between their terminals.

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

When you return, the decision is visible alongside the evidence. You can open
Sam's test run, ask a follow-up question or change the scope. Suppose you decide
to hold the release and ask for a migration plan. That decision should stay
with the work, including when a terminal restarts or a different reviewer takes over.

The team should be able to report **patch reviewed, release on hold**. A green
test run and permission to ship are separate decisions.

## What the product should make easy

| Management question | What the workspace should show |
| --- | --- |
| Who owns this? | One accountable lead, the people doing the work and the reviewer. |
| What changed while I was away? | A short update with links to the thread, changes and test runs. |
| Where am I needed? | Blockers and approval requests, each with the options and consequences. |
| Can I trust the result? | The acceptance criteria, independent review, failed checks and remaining risks. |
| What happens when the team changes? | An explicit handoff of open work and updated responsibilities that preserve the team's existing agreement. |

The manager should be able to work through a lead, message an agent directly,
or inspect a terminal. Each view should point back to the same work. A quiet
terminal could mean an agent is waiting for a decision, has finished, or has
lost its connection. The team needs an explicit way to tell you which.

## Where TermGrid stands today

You can [build and launch a team](team-directory.md), define reporting lines,
approve instructions, select a project and inspect live terminals. TermGrid
runs one active team per installation. aiChat remains a separate prerequisite
for chat-enabled agents. Saving a reporting line alone does not automate delegation.

The conversation above illustrates a product direction. Slack is a familiar
example of asynchronous teamwork, with no dependency on Slack itself. The
[proposed architecture](architecture.md#proposed-unified-workspace) shows how
the pieces could fit together without committing to a particular deployment model.
