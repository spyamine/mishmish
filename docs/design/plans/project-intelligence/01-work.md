# 01 · Shared work across interfaces

**Prerequisite** — none. **Outcome** — delegate in the dashboard, inspect privately in the terminal, restart and resume the same interrupted work.

### 01A · Capture today's contracts

Start here. Change tests only. Read `agent.py` methods `delegate_command`, `delegate` and `_run_delegate_task`, `tasks.py` methods `create` and `claim`, and `dashboard.py` methods `delegate` and `_start_job`.

1. In `tests/test_work_contract.py` reuse temporary workspace and fake worker patterns from test_delegation.py. Create fixtures for an ordinary folder, an empty repository and a repository with a first commit.
2. Characterize tracked create, duplicate delivery, list, status, interruption, resume and completed rejection. Reopen the store between attempts. Assert one base commit, one worktree and one active attempt.
3. In test_dashboard.py pin the current POST /api/delegate job envelope and legacy one-off behavior. Capture explicit once, group privacy, assistant restrictions, heartbeat and helper denials. Assert against observable results rather than private method names.
4. Document the compatibility matrix in the test module. Label the intentional difference between tracked and one-off. Reserve the new dashboard opt-in for 01C.

**Pass** — tests run offline against unchanged runtime code. Two concurrent claims cannot launch two workers. Record any existing violation separately before changing behavior.

### 01B · Separate work operations from rendering

Introduce `work_service.py` with a request carrying project, origin, actor, privacy, operation, task ID, goal, program and delivery ID. Derive trusted fields from the adapter. Add structured summaries and details to tasks.py. Keep list/status string formatters as wrappers. Route Agent.delegate_command through the service and inject the existing runner. Preserve locks, approval callbacks, stop, steering and account choice.

**Pass** — existing command output and privacy tests pass. A duplicate request returns the original task. A different actor cannot gain visibility by supplying a task ID. A one-off action remains explicitly selectable.

### 01C · Bring the dashboard onto the shared path

Keep legacy POST /api/delegate requests compatible. Add explicit tracked mode to the dashboard form, show where changes land and expose list, details and resume through /api/work. Preserve ephemeral job handles for progress. Existing /api/tasks handles dashboard operations such as login. Keep those IDs distinct. Generate a delivery ID once per submission and reuse on retry. Bind status and callbacks to the originating project. Offer one-off in folders without a first commit and never switch execution mode silently.

**Pass** — refresh during a fake run, inspect it via /delegate status, interrupt, restart and resume by ID. Test stale project selection, duplicate POST, missing Git, keyboard navigation and stop. No implicit worktree merge.

### 01D · Finish parity and publish the first slice

Route terminal, Telegram, Discord and dashboard work operations through the shared contract. Preserve private-only task management and existing explicit one-off behavior. Add `mish work list|status`, help, dashboard coverage and a concise task view. Add parity cases for denial, approval, busy, failure and completion. Keep unrelated dashboard admin jobs ephemeral.

**Pass** — demonstrate the outcome above with a fake worker and a temporary Git project. Confirm a group cannot inspect private work and a second resume cannot claim a running attempt.

**Tests** — test_work_contract.py, test_delegation.py, test_dashboard.py, test_dashboard_parity.py, test_dashboard_truth.py, test_channels.py, test_cli_and_discord.py and test_steering.py.

**Rollback** — revert the new UI mode and adapter wiring. This section requires no schema migration.
