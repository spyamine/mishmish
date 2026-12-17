# 02 · Permissions and private state

**Prerequisite** — 01. **Outcome** — the owner can predict what each interface and brain can do and what will travel in Git.

### 02A · Compute one effective policy

Map permissions.py, safety.py, workspace.py and provider restrictions into a decision function taking project, origin, profile, action, target and provider capabilities. Return allow, ask or deny with a reason and enforceable scope. Build a table-driven characterization suite first. Preserve stricter shared settings, local grants, legacy semantics, remote independence and task-scoped approvals.

Separate the authenticated person from the conversation in WorkRequest. Keep the session key for delivery, routing and locks. Resolve a stable local owner from trusted interface context and explicit private account links. Channel admission alone grants no owner identity. Keep legacy tasks accessible to the local project owner. Show a local review step for ambiguous existing remote accounts and support revocation. Defer team roles.

Define decisions for list, inspect, start, resume, stop, steer and approve. Check project, linked identity, conversation privacy, current channel limits and the original task's authority. A switch of channel must never expand execution permissions. Section 02 defines permission decisions for future controls. Section 04 wires them to live attempts.

**Pass** — compare old and new decisions across profiles × modes × channels × representative actions. Investigate every difference. A stricter setting always wins where restrictions intersect.

**Identity check** — the same owner can inspect a terminal task through an explicitly linked private chat. A second allowed account, a revoked link and a group cannot discover it by ID or list. Test existing projects with one and multiple allowed accounts.

### 02B · Enforce at execution and explain

Route tools.py, approval_bridge.py, delegate.py, MCP and provider launch through the resolver. Recheck at execution and resume. Bind approvals to immutable project, task, attempt, action and expiry. Reject stale decisions and unsupported isolation instead of claiming guarantees. Add an effective access summary to doctor, permission commands and dashboard. Present Assistant, Developer and Autonomous. Retain legacy parsing and advanced settings.

**Pass** — a permission change while waiting prevents a stale grant. An unattended action requiring approval waits or stops. Local profile changes never expand remote access. Test both native providers and Mishmish tools with doubles.

**Private work check** — apply the same privacy boundary to task files, worktrees, reports, tool output and attached context. For restricted conversations, disable any shell or provider path that cannot enforce it. Place a unique marker in a temporary private report. Verify that it stays out of group responses, file and shell results, provider context and logs visible to other users. Verify a linked owner can still inspect it privately.

### 02C · Separate personal and portable knowledge

Inventory USER.md, PREFERENCES.md, daily notes, MEMORY.md, TOOLS.md, lessons and generated state. For new workspaces default personal facts, preferences and daily notes to ignored paths. Keep reviewed project knowledge portable. Update PRIVATE_PATTERNS, templates, workspace context, gitsetup.py, chats.py and learning.py together. Verify the result with git check-ignore and git ls-files.

**Pass** — in a temporary travel project, stage a representative set and inspect the index. Personal, session and runtime fixtures stay local. Approved project facts travel. Local-only mode still ignores the entire folder.

### 02D · Migrate existing workspaces safely

Add a dry-run privacy report distinguishing tracked, ignored and mixed files. Offer owner-selected copies into local storage with backups and conflict detection. Never automatically untrack files, rewrite history or commit. Warn about existing tracked copies. Keep old readers until the owner verifies the result. Update Git help and architecture documentation.

**Pass** — repeat migration twice, simulate a failed copy, restore a backup and compare content. Existing mixed notes remain readable without duplicate prompt injection. A cloned project cannot import the original machine's grants.

### Follow-up to the review of ebc3453

Strengthens 02A–C. No new work item. A conversation keeps one audience for life: when ownership or authorization changes, archive it with its original access and start an empty one. Automatically learned lessons stay private until the owner promotes them. Approvals inside tracked work carry the task and attempt number.

**Pass** — a marker said in a private chat never returns after revocation through provider threads, stored messages, handoff notes, queued requests, recall, or background learning. The owner can still read it in History. Unreviewed lessons stay out of Git, sharing, exports, skills and shared prompts. An approval for an ended attempt does nothing.

### Follow-up to the review of 8ce0e24

Strengthens 02B–D. No new work item. A request that waits keeps the rights it was asked with. It never runs with more than those, or more than its place has now; more takes an explicit adoption by the owner. New text about the owner goes only to a place git ignores and doesn't track, apart from the older files, which are only read.

**Pass** — a request queued by an unlinked account, then linked, reaches no owner turn and isn't run. It is neither elevated nor lost across linking, unlinking, setting changes, older entries, crashes and stops. With USER.md, PREFERENCES.md and a daily note tracked, closing a chat and learning a preference leave `git diff` empty, and each text is in the prompt once.

**Tests** — test_queue_authority.py, test_private_writes.py, test_access_change.py and test_learned_privacy.py, with test_project_permissions.py, test_safe_defaults.py, test_safety.py, test_account_safety.py, test_gitsetup.py, test_workspace.py and new test_privacy_migration.py.

**Rollback** — keep the stricter restrictions and ignored paths. Restore content from a private backup only after checking for newer edits.
