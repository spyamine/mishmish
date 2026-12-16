# Mishmish product and architecture review

**16 December 2026 · Direction endorsed by the owner · Source snapshot `d8991c0`**

[Implementation sections](../plans/2026-12-16-project-intelligence.md) · [Progress](../PROGRESS.md)

> Give every project a persistent intelligence that knows its history, understands its owner, keeps working independently and grows more capable over time.

## The product decision

A person should be able to start work in the terminal, leave, check progress privately from a phone, come back after a provider outage and see precisely what happened. The next project should benefit from what the owner deliberately shares. Each project keeps its own identity, history and permissions.

This direction serves software, architectural projects, research, client work and personal archives. A Git repository makes isolated code changes possible. Ordinary folders must still support conversations, knowledge, reminders and reviews.

Preserve the birth ritual, flowers, voice, personality, editable Markdown, portable project folder, multiple subscriptions, local models, automatic failover within consent, and terminal, Telegram, Discord and dashboard access. Keep useful status messages prominent and make decorative chatter adjustable.

## Assessment at the review date

These scores express product judgment from reading the code. They are neither benchmarks nor progress measures.

| Capability | Assessment | Reason |
|---|---:|---|
| Identity | 9/10 | Distinctive, personal onboarding |
| Portability | 9/10 | A project carries its character and accumulated context |
| Brain orchestration | 9/10 | Account chains, quota tracking and provider handoff |
| Channels | 8/10 | Enough entry points for the next stage |
| Memory and learning | 7/10 | Many useful stores with overlapping responsibilities |
| Permissions | 7/10 | Granular controls are hard to reason about together |
| Delegation | 7/10 | Persistent attempts and isolated worktrees exist |
| Everyday experience | 6/10 | Too many internal concepts surface in normal use |
| Autonomy | 5/10 | Limited structured recovery and independent verification |
| Self-improvement | 5/10 | Saving knowledge is easier to measure than proving usefulness |
| Multi-project intelligence | 4/10 | Discovery exists, coordinated work is early |

## Decisions and trade-offs

| Area | Keep and combine | Add or change |
|---|---|---|
| Work | Delegation, deferred requests, recurring checks and work reported by the dashboard | One task identity across attempts, checkpoints, evidence, budgets and missions |
| Knowledge | User facts, preferences, daily notes, lessons, skills, history review and hive sharing | Identity, Personal, Project and Expertise views with source, scope, correction and forgetting |
| Brains | Accounts, ordered chains, models, limits, consent and fallback | Auto, Best, Economy and Private presets with explainable choices and advanced overrides |
| Trust | Profiles, channel restrictions, tool rules, approval bridge and provider limitations | Assistant, Developer and Autonomous plus a readable effective-permissions view |
| Watches | HEARTBEAT.md and notification delivery | Deterministic checks where possible, last successful check, overdue and unknown states |
| Garden | Project discovery, aliases and machine-local state | Project overview, approvals, explicit transfers, cross-project assignments |
| Growth | Lessons, reviewed skills, flowers and levels | Verified reuse, corrections, confidence, provenance and retirement |
| Setup | Birth and optional voice | Optional project discovery, PROJECT.md and DECISIONS.md, simpler defaults |

Personal preferences and daily notes can currently travel under default Git patterns. Default new personal material to local storage. Review existing tracked material with its owner. A Git ignore rule alone cannot undo prior publication.

## Architecture

Keep a modular Python application. The interfaces call shared operations and render results. The runtime coordinates six responsibilities.

1. **Identity and knowledge** assemble bounded context from editable sources. Any retrieval index can be rebuilt.
2. **Brain engine** selects eligible providers, records why and hands off progress.
3. **Work engine** persists tasks, attempts, verification and mission dependencies.
4. **Trust** resolves permissions and approvals for each concrete action.
5. **Skills and tools** execute permitted actions and return evidence.
6. **Scheduler** creates due work and handles recovery in an optional local runtime.

The Garden reads project summaries and dispatches explicit requests through those same operations. Keep private execution state in local SQLite. Keep transferable knowledge readable. Keep conversations lightweight. Only work that needs tracking or recovery needs a durable task.

Extract behavior incrementally from agent.py, cli.py, dashboard.py, dashboard_actions.py and workspace.py. Move formatting into interface code and keep provider-native histories intact. Avoid a wholesale package rename. Existing garden.py handles visual styling and existing tasks.py handles delegation. Give new modules distinct names until their callers migrate.

## Everyday experience

| Destination | What the owner finds |
|---|---|
| Garden | Projects, recent activity and decisions waiting for attention |
| Chat | Conversation, voice, steering and stopping |
| Work | Missions, tasks, checks, evidence and approvals |
| Knowledge | Identity, personal preferences, project decisions and expertise |
| Settings | Brains, permissions, channels and appearance |

Aim for `mish`, `mish init`, `mish garden`, `mish work`, `mish memory`, `mish settings` and `mish serve`. Preserve existing commands, scripts and noninteractive behavior. Surface a human explanation of limited or offline operation. Keep technical diagnostics available.

## Deliberate deferrals

Defer the TypeScript runtime, additional messaging channels, distributed services and broad UI rewrites. Retire duplicated execution paths only after compatibility tests pass. Fold hive and caretaker terminology into sharing and offline controls. Replace volume-based growth incentives gradually. Keep isolation improvements on the trust roadmap and distinguish approval prompts from actual process isolation.

## How to judge the result

Use four demonstrations in sequence. Resume one delegated task from another private interface. Recover a mission after an interrupted action without repeating it. Coordinate two projects without leaking private notes. Show a learned procedure succeeding again with evidence and then correct it. The [plan](../plans/2026-12-16-project-intelligence.md) defines the release gates.
