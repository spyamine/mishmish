# Mishmish implementation progress

[Execution plan](plans/2026-12-16-project-intelligence.md) · [Product review](specs/2026-12-16-project-intelligence.md)

**Next up — run CI on section 01 to close its gate**, then [02A · Compute one effective policy](plans/project-intelligence/02-trust.md#02a--compute-one-effective-policy).

**4 of 32 items done · 0 of 8 section gates passed · 0 active · 0 blocked**

Section 01 is built and passes locally. Its gate stays pending until Linux and Windows CI have run. Counts track accepted work items, not estimated effort.

## Section board

| Section | Items done | Gate | Depends on |
|---|---:|---|---|
| [01 · Shared work across interfaces](plans/project-intelligence/01-work.md) | 4/4 | Pending (local passed, CI not run) | Ready |
| [02 · Permissions and private state](plans/project-intelligence/02-trust.md) | 0/4 | Pending | 1 |
| [03 · Knowledge and project understanding](plans/project-intelligence/03-knowledge.md) | 0/4 | Pending | 2 |
| [04 · Durable work and verified recovery](plans/project-intelligence/04-recovery.md) | 0/4 | Pending | 3 |
| [05 · Missions and spending limits](plans/project-intelligence/05-missions.md) | 0/4 | Pending | 4 |
| [06 · Watches and optional background runtime](plans/project-intelligence/06-watches.md) | 0/4 | Pending | 5 |
| [07 · The personal Garden](plans/project-intelligence/07-garden.md) | 0/4 | Pending | 6 |
| [08 · Verified learning and brain selection](plans/project-intelligence/08-growth.md) | 0/4 | Pending | 7 |

## Work items

Unchecked means queued. Append Active, Blocked with the reason, or Review while work is underway. Check an item only with passing evidence in the log. Update totals, section gate and next action together. Record a failed gate even when all four items are checked. Reopen an item if a regression invalidates the evidence.

### 01 · Shared work across interfaces

- [x] [01A · Capture today's contracts](plans/project-intelligence/01-work.md#01a--capture-todays-contracts)
- [x] [01B · Separate work operations from rendering](plans/project-intelligence/01-work.md#01b--separate-work-operations-from-rendering)
- [x] [01C · Bring the dashboard onto the shared path](plans/project-intelligence/01-work.md#01c--bring-the-dashboard-onto-the-shared-path)
- [x] [01D · Finish parity and publish the first slice](plans/project-intelligence/01-work.md#01d--finish-parity-and-publish-the-first-slice)

### 02 · Permissions and private state

- [ ] [02A · Compute one effective policy](plans/project-intelligence/02-trust.md#02a--compute-one-effective-policy)
- [ ] [02B · Enforce at execution and explain](plans/project-intelligence/02-trust.md#02b--enforce-at-execution-and-explain)
- [ ] [02C · Separate personal and portable knowledge](plans/project-intelligence/02-trust.md#02c--separate-personal-and-portable-knowledge)
- [ ] [02D · Migrate existing workspaces safely](plans/project-intelligence/02-trust.md#02d--migrate-existing-workspaces-safely)

### 03 · Knowledge and project understanding

- [ ] [03A · Catalog existing sources](plans/project-intelligence/03-knowledge.md#03a--catalog-existing-sources)
- [ ] [03B · Build bounded context](plans/project-intelligence/03-knowledge.md#03b--build-bounded-context)
- [ ] [03C · Give the owner control](plans/project-intelligence/03-knowledge.md#03c--give-the-owner-control)
- [ ] [03D · Offer project discovery](plans/project-intelligence/03-knowledge.md#03d--offer-project-discovery)

### 04 · Durable work and verified recovery

- [ ] [04A · Version the task store](plans/project-intelligence/04-recovery.md#04a--version-the-task-store)
- [ ] [04B · Unify deferred work and transitions](plans/project-intelligence/04-recovery.md#04b--unify-deferred-work-and-transitions)
- [ ] [04C · Checkpoint provider handoffs](plans/project-intelligence/04-recovery.md#04c--checkpoint-provider-handoffs)
- [ ] [04D · Verify completion](plans/project-intelligence/04-recovery.md#04d--verify-completion)

### 05 · Missions and spending limits

- [ ] [05A · Define a mission](plans/project-intelligence/05-missions.md#05a--define-a-mission)
- [ ] [05B · Execute eligible tasks](plans/project-intelligence/05-missions.md#05b--execute-eligible-tasks)
- [ ] [05C · Enforce budgets](plans/project-intelligence/05-missions.md#05c--enforce-budgets)
- [ ] [05D · Present mission progress](plans/project-intelligence/05-missions.md#05d--present-mission-progress)

### 06 · Watches and optional background runtime

- [ ] [06A · Separate check execution from alerting](plans/project-intelligence/06-watches.md#06a--separate-check-execution-from-alerting)
- [ ] [06B · Add predictable checks](plans/project-intelligence/06-watches.md#06b--add-predictable-checks)
- [ ] [06C · Coordinate the scheduler](plans/project-intelligence/06-watches.md#06c--coordinate-the-scheduler)
- [ ] [06D · Make unattended work visible](plans/project-intelligence/06-watches.md#06d--make-unattended-work-visible)

### 07 · The personal Garden

- [ ] [07A · Aggregate local summaries](plans/project-intelligence/07-garden.md#07a--aggregate-local-summaries)
- [ ] [07B · Build Garden and simplify navigation](plans/project-intelligence/07-garden.md#07b--build-garden-and-simplify-navigation)
- [ ] [07C · Centralize pending decisions](plans/project-intelligence/07-garden.md#07c--centralize-pending-decisions)
- [ ] [07D · Share explicitly and assign work](plans/project-intelligence/07-garden.md#07d--share-explicitly-and-assign-work)

### 08 · Verified learning and brain selection

- [ ] [08A · Measure reuse](plans/project-intelligence/08-growth.md#08a--measure-reuse)
- [ ] [08B · Promote skills and revise growth](plans/project-intelligence/08-growth.md#08b--promote-skills-and-revise-growth)
- [ ] [08C · Introduce brain presets](plans/project-intelligence/08-growth.md#08c--introduce-brain-presets)
- [ ] [08D · Evaluate before changing defaults](plans/project-intelligence/08-growth.md#08d--evaluate-before-changing-defaults)

## Evidence and decisions

### 2026-12-16 · Planning baseline · d8991c0

- Owner endorsed the project intelligence direction. Eight delivery sections proposed. No production changes.
- Ran the four-suite baseline command in the [plan](plans/2026-12-16-project-intelligence.md) using the local Python 3.10 environment. Delegation, dashboard, dashboard parity and project permissions yielded **148 passed in 9.33 seconds**.
- One PytestConfigWarning reported an unknown timeout option. The local interpreter could not find pytest_timeout. Install the dev extra before relying on timeout enforcement. Full suite, platform CI and demos remain pending.
- Documentation validation passed for all 61 new links and all 32 ordered work item IDs.
- Next decision point follows 01A. Compare existing behavior with the target and record any unexpected gaps before extracting shared operations.

### 2026-12-16 · Section 01 · 01A to 01D done, gate pending · from 0010ba7, uncommitted

- **01A** — `tests/test_work_contract.py` holds the compatibility matrix and characterizes tracked work; `test_dashboard.py` pins the one-off `/api/delegate` envelope. All passed against unchanged runtime code. The two-claims test was checked by removing the guard in `claim`: it then fails with two workers.
- **01B** — `work_service.py` (request, authorization, accept, view) and structured `summaries`/`details` in `tasks.py`. `Agent.delegate_command` is a wrapper, and its outputs are unchanged.
- **01C** — `/api/work`, `/api/work/task`, `/api/work/resume`, a Tracked choice in the hand-off form (one-off stays selected) and a Work page. Requests carry their project and a delivery ID.
- **01D** — terminal, CLI, Telegram, Discord and dashboard run the same parity cases. `mishmish work list|status`, help, README, architecture and changelog.
- **Tests** — baseline for the section's files: 210 passed. Full suite at the end, one process per file, macOS, Python 3.10: **1627 passed, 1 skipped**. pytest-timeout isn't installed locally. **CI (Linux, Windows, Python 3.13): not run.**
- **Demo** — fake worker, temporary Git project, headless browser. Started from the dashboard, reloaded, read with `/delegate status`, second resume refused, dashboard killed with `kill -9`, shown as interrupted, resumed by ID in a new process to completion with its earlier file intact. One task, one worktree, project folder untouched. Also: keyboard selection, no Git, lost answer then retry, Stop, page left open on another project. Group refusal is covered by tests, not by the demo.
- **Found and fixed** — `/delegate list|status` from Telegram and Discord identified itself as the `terminal` conversation. Opening another project was possible during a run, which lost its approvals and Stop button. The Files page would have listed every file of each worktree.
- **Left for section 02** — a brain in a group can still reach task records through its shell or file tools, subject to the safety mode. Everyone in `allowed_user_ids` counts as the owner and sees the same tasks.
- **Compatibility and rollback** — no schema change. `/api/delegate` is unchanged. Reverting the change leaves existing tasks readable by the previous version.
- **Next exact action** — commit, let CI run on all platforms, record it here and close the gate. Then 02A.

### 2026-12-16 · Architecture review of bbc4785 · Plan amended

- Retain the Section 01 implementation. Its cross-platform validation remains pending. The original demo covers direct group commands only. Tool-mediated privacy and distinct owners still need verification.
- [02A–B](plans/project-intelligence/02-trust.md) now require explicit owner links, per-action policy and private task isolation across tools.
- [04A–B](plans/project-intelligence/04-recovery.md) now require a session-independent runner, non-Git review and cross-channel control of a specific attempt.
- These are acceptance criteria for existing items. No new implementation credit. Next engineering item remains 02A after the Section 01 gate.

### Template for the next update

Copy this block for each work item or gate.

- Date, ID, status, starting revision and change reference —
- Behavior delivered and files touched —
- Commands run, pass/fail counts and demo evidence —
- Compatibility, privacy and rollback checks —
- Decisions, blockers and remaining risks —
- Next exact action —
