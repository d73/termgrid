# TermGrid `config/` Guide

The canonical configuration reference lives in [docs/readme-config.md](../docs/readme-config.md). It covers:

- JSONC syntax, file roles, and inheritance from `config/default.template.jsonc`
- Layout, catalog, and pane recipe schemas
- Variable scoping, `${...}` substitution, and generated instruction placeholders
- Service HTTP readiness checks, workspace grid limits, and validation commands

## Managed agent streaming

The shared `ai_wrapper` template sets `"mode": "stream"`. Managed panes use ACP v1 over
stdio. TermGrid streams messages and available tool display text into the conversation.
The shared `"verbosity": "concise"` setting keeps tool titles visible, with expandable output
and failures shown in full up to the transcript limit. Use `minimal` for messages only
or `verbose` for individual tool updates. Provider permission modes are configured independently.

Install `@agentclientprotocol/claude-agent-acp` and `@agentclientprotocol/codex-acp`
globally with npm and make Node available on PATH, or install their native executables
on PATH. Antigravity uses `agy acp`. Sign in with each provider before launching a team.

During a turn, Ctrl+Enter steers Claude and Codex through the advertised
`_session/steering` extension and Agy through another `session/prompt`.
Resolve pending approvals or questions first. Queue schedules a separate turn
and is the default when an adapter lacks steering support.
