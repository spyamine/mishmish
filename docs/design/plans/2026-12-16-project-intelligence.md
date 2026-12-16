# Mishmish execution plan

[Progress and next action](../PROGRESS.md) · [Approved direction and review](../specs/2026-12-16-project-intelligence.md)

**Start with [01A](project-intelligence/01-work.md#01a--capture-todays-contracts).** Work one item at a time. Stop at the requested section boundary. Each file contains four independently reviewable items, tests, a demonstration and a rollback path. The tracker owns status. This plan describes scope.

## Release sequence

| Phase | Section | Deliverable |
|---|---|---|
| Consolidation | [01 · Shared work](project-intelligence/01-work.md) | One private task across dashboard, terminal and bots |
| Consolidation | [02 · Trust](project-intelligence/02-trust.md) | Effective access and safe project travel |
| Consolidation | [03 · Knowledge](project-intelligence/03-knowledge.md) | Explainable project memory and discovery |
| Autonomy | [04 · Recovery](project-intelligence/04-recovery.md) | Durable attempts, handoffs and verified results |
| Autonomy | [05 · Missions](project-intelligence/05-missions.md) | Goals, dependencies, budgets and stopping |
| Autonomy | [06 · Watches](project-intelligence/06-watches.md) | Reliable checks and optional runtime |
| Garden | [07 · Garden](project-intelligence/07-garden.md) | Multi-project overview, approvals and explicit sharing |
| Growth | [08 · Growth](project-intelligence/08-growth.md) | Evidence-based learning, skills and routing presets |

The sequence is a proposed delivery order. Ship section 01 independently. Gate broader defaults at the end of each phase. Keep the public roadmap aligned when features ship.

## Working agreement

1. Read the tracker, relevant section and current source. Check for local edits. Record the starting revision, chosen ID and actual baseline. Update the plan if a premise changed.
2. Mark one item Active. Add a focused failing regression test for changed behavior, or a passing characterization test for unchanged behavior. Use temporary projects, fake providers and clocks. Keep real accounts and external notifications out of automated tests.
3. Implement the smallest shared operation, then connect its adapters. Python 3.10+ remains supported. New module names in the briefs are proposals. Avoid package moves during behavior changes.
4. Run the item's focused tests and adjacent permission, migration or parity cases. Record commands, results, changed files, unresolved issues and a commit or diff reference in the tracker. Include failures. Mark Done only after its pass criteria are met.
5. At each section boundary run the full suite, check documentation and execute its demo. Record local and CI results separately. Keep the gate pending if evidence is missing. Update the next action before stopping.

## Repeatable checks

Run from the repository root. Use the corresponding virtual environment interpreter on Windows. Install the project's dev extra in a development environment if needed. The timeout setting requires pytest-timeout.

```sh
git status --short
git rev-parse --short HEAD
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_delegation.py tests/test_dashboard.py tests/test_dashboard_parity.py tests/test_project_permissions.py
# After 01A adds the contract suite
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_work_contract.py
# Section gate
.venv/bin/python -m pytest -q -p no:cacheprovider
git diff --check
```

CI currently covers Python 3.10 and 3.13 on Linux, macOS and Windows. Exercise each platform when changes involve Git, paths, process ownership or SQLite locking. Record any unavailable results as pending.

## Who owns the work?

Mishmish keeps the task and its history in the project. The owner controls it through authorized interfaces. A conversation carries requests and a brain executes an attempt. Closing a conversation or switching brains must preserve the objective, permissions and evidence.

| Decision | Implementation | Demonstration |
|---|---|---|
| Who can act | [02A–B](project-intelligence/02-trust.md) | A linked owner and a second allowed user receive different decisions on the same task. |
| What runs and where | [04A–B](project-intelligence/04-recovery.md) | A runner executes a review without Git or a chat session. A linked owner can stop a terminal task from a private bot. |
| How work starts | [05A](project-intelligence/05-missions.md) | Preview the recommended strategy, destination and permissions. Require a deliberate choice before changing isolation. |
| How work scales | [07C](project-intelligence/07-garden.md) and [08C](project-intelligence/08-growth.md) | Garden controls reuse task authorization. Brain selection respects the chosen execution strategy. |

## Design contracts across sections

- **Identity** — project, owner, channel, session, task, attempt and delivery are different keys. Authenticate at the boundary. Resolve project scope before any lookup. An ephemeral UI job can point to a durable task.
- **Storage** — private task state stays under .mishmish/tasks/. Preserve existing task IDs, request deduplication, base commits, worktrees, provider histories and protected local settings. Test both upgrades and fresh installs. Maintain one writer per migration path.
- **Execution** — conversations can complete immediately. Tracked work has one active attempt. Waiting, blocked and unknown are visible. A provider response alone cannot prove execution. Avoid retries of uncertain external effects.
- **Compatibility** — keep existing command aliases, settings and HTTP response shapes during transition. Update dashboard coverage maps, help, README and docs/ARCHITECTURE.md with the feature they describe. Extract common operations from agent.py and CLI/dashboard handlers as callers migrate.
- **Privacy** — log identifiers and redacted outcomes. Never check private fixtures, credentials, raw conversations or personal workspace data into progress evidence. Keep secrets and generated indexes outside portable content.
- **Scope** — no automatic publishing, integration of worktrees, account expansion, new messaging channels, new runtime language or distributed infrastructure in this plan.

## Phase demonstrations

| Gate | Evidence to attach |
|---|---|
| Consolidation | Cross-interface resume, permission denial and staged Git file inventory, plus a corrected memory after restart |
| Autonomy | Crash between effect and receipt, verified mission outcome, enforced budget and missed-check recovery |
| Garden | Two isolated fixture projects, one authorized approval and one deliberately shared lesson |
| Growth | Reproducible skill evidence, correction and comparative routing report including Private mode |

For a future session, ask to execute section 01, or to continue the next open item in docs/design/PROGRESS.md. A section request includes its demonstration and tracker update.
