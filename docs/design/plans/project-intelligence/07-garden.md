# 07 · The personal Garden

**Prerequisite** — 06. **Outcome** — inspect two projects, resolve an approval and transfer one reviewed lesson without mixing their private state.

### 07A · Aggregate local summaries

Extend projects.py and homestore.py with stable local registration, canonical path and last-seen metadata. Handle moved, missing, cloned and aliased folders. Read a bounded snapshot of work counts, watches, freshness and brain availability. Avoid initializing projects, executing instructions or invoking providers while listing. Keep visual garden.py separate.

Give each project one reusable identity, and use it everywhere a project is named: registration, WorkRequest, Grant, execution context, links and receipts. A folder path is where a project was last seen, not who it is. Keep the identity in local private state, bound to this computer's registration, so a cloned or copied folder never inherits it. Moving a project keeps its identity once the owner confirms. Owner links, grants and approvals belong to one identity and are decided in that project. Listing a project gives no authority over it.

**Pass** — two temporary projects, a duplicate alias, a clone and an unavailable folder yield distinct, accurate status rows with explicit stale markers. Listing causes no worker launches.

**Identity check** — a request, approval or link made for project A is refused in B, in a clone of A, in a copy restored over A's old path and in a new project created there. After a confirmed move, A's tasks keep working and approvals from before the move must be asked again. An identity written in a project's shared files is ignored. An account that is the owner in A gets no access to B's private summary.

### 07B · Build Garden and simplify navigation

Add mish garden and a dashboard landing page. Group navigation into Garden, Chat, Work, Knowledge and Settings. Show attention first, then active and quiet projects. Link to existing views, preserve old commands and deep links, support keyboard and narrow screens. Keep plain mish behavior compatible for pipes and scripts. Place voice and decorative output preferences in Settings.

**Pass** — switch projects during an active job. Late events stay associated with their origin. Verify empty, busy, stale, offline and error states. Confirm no private content appears in overview metadata.

### 07C · Centralize pending decisions

Collect minimal approval summaries. Open details in the originating project and verify identity, task, action, expiry and current permissions before consuming a decision exactly once. Handle disconnected or stopped runtimes explicitly. Preserve per-channel grants.

**Pass** — an expired request, wrong project, stale tab and double click cannot authorize work. A valid response reaches exactly one waiting attempt.

### 07D · Share explicitly and assign work

Offer a source preview, destination, redaction, conflict handling and provenance for selected knowledge. Map existing hive sharing to these operations. A cross-project assignment creates a new destination task with its own permissions, budget and acceptance. Exchange only approved inputs and result summaries. Keep inherited code and skills under review.

**Pass** — transfer one synthetic lesson between projects containing distinct private markers. Inspect files, prompts, logs and summaries for leaks. Denial leaves the destination unchanged. Revoking a link stops future transfers and explains existing copies.

**Tests** — test_aliases.py, test_dashboard.py, test_dashboard_parity.py, test_growth.py and new test_project_isolation.py.

**Rollback** — disable aggregation and transfers while retaining direct project access. Preserve receipts and previously accepted work.
