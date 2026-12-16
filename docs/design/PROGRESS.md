# Mishmish implementation progress

[Execution plan](plans/2026-12-16-project-intelligence.md) · [Product review](specs/2026-12-16-project-intelligence.md)

**Next up — [01A · Capture today's contracts](plans/project-intelligence/01-work.md#01a--capture-todays-contracts).** Start with tests only. No application implementation has started.

**0 of 32 items done · 0 of 8 section gates passed · 0 active · 0 blocked**

Planning documents and baseline checks are complete. Counts track accepted work items, not estimated effort. The local timeout warning is recorded below.

## Section board

| Section | Items done | Gate | Depends on |
|---|---:|---|---|
| [01 · Shared work across interfaces](plans/project-intelligence/01-work.md) | 0/4 | Pending | Ready |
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

- [ ] [01A · Capture today's contracts](plans/project-intelligence/01-work.md#01a--capture-todays-contracts)
- [ ] [01B · Separate work operations from rendering](plans/project-intelligence/01-work.md#01b--separate-work-operations-from-rendering)
- [ ] [01C · Bring the dashboard onto the shared path](plans/project-intelligence/01-work.md#01c--bring-the-dashboard-onto-the-shared-path)
- [ ] [01D · Finish parity and publish the first slice](plans/project-intelligence/01-work.md#01d--finish-parity-and-publish-the-first-slice)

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

### Template for the next update

Copy this block for each work item or gate.

- Date, ID, status, starting revision and change reference —
- Behavior delivered and files touched —
- Commands run, pass/fail counts and demo evidence —
- Compatibility, privacy and rollback checks —
- Decisions, blockers and remaining risks —
- Next exact action —
