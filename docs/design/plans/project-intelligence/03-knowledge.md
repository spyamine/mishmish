# 03 · Knowledge and project understanding

**Prerequisite** — 02. **Outcome** — ask what Mishmish knows, see why, correct it and control where it applies.

### 03A · Catalog existing sources

Create knowledge.py adapters for identity, personal facts, project facts and expertise. Map templates, daily notes, learning.py, experience.py, history_review.py and skills.py. Give each item a stable identifier, source reference, scope, author or origin, review status and dates. Treat handoff notes as temporary execution context. Keep Markdown authoritative. Add a private rebuildable index only if retrieval measurements justify it.

Record visibility separately from scope and trust. Visibility says who may read an item: owner only, or anyone in the project's conversations. Keep provenance: the source conversation or file, that source's access when the item was made, the author (owner, Mishmish, helper, import) and who promoted it when. Read the existing `access`, `private` and `review: pending` markers. An item with missing or contradictory markers is owner only. An item derived from several sources takes the strictest visibility.

**Pass** — catalog a legacy fixture without rewriting it. Editing, removing and reloading a file changes the catalog. Unreviewed or quarantined material cannot become trusted instructions.

**Visibility check** — every catalog item has a visibility and an origin. Lessons and facts from a private conversation are owner only, including those saved before markers existed whose tag says they were learned from a chat: list these for review without moving them. Changing an account link never changes an item's visibility. A hand-edited file that drops a marker cannot widen it silently.

### 03B · Build bounded context

Extract prompt assembly from workspace.py incrementally. Preserve stable identity and operating instructions. Select relevant knowledge within a configurable budget after filtering by scope. Deduplicate recalled lessons, daily notes and handoff text. Add diagnostics for selected sources and omitted items without logging private bodies. Retain provider-native history and reload edits between steps.

Make authorization an input of retrieval and assembly, not of rendering. Pass an explicit audience (project, person, conversation access) to every source. Filter before ranking, counting, budgeting and deduplication, so a hidden item affects neither results nor diagnostics. Deny when the audience is missing. Use one assembly path for main brains, step-by-step brains, Legume mode, helpers, look-backs and task workers. Keep the Section 02 rule that a conversation has one audience, and check it again before each prompt is sent.

**Pass** — snapshot prompts for new, mature, remote and limited local sessions. A private marker never appears outside its permitted scope. Large fixtures respect the retrieval budget and preserve the active objective.

**Authorization check** — run one marker matrix over every source and every prompt path, for the owner, a guest, a group, a revoked account and a relinked one. Revoke between retrieval and sending: nothing is sent. Diagnostics shown to a guest don't reveal that hidden items exist. A new source without a declared visibility fails the test.

### 03C · Give the owner control

Add shared list, explain, correct, forget and promote operations to chat, CLI and dashboard Knowledge. Show a preview before cross-scope promotion. Support undo of ordinary edits and explain the limits of removal from old chat logs, backups and Git. Invalidate derived copies and prevent automatic relearning from the same rejected source. Keep old commands working.

Promotion is an owner's action on one exact version of an item. Show its full text, origin, current and new readers, and whether it will travel in Git or reach the hive. Keep "trust it" and "let others read it" as separate choices. Bind the promotion to the reviewed content, so a later edit by a brain needs a new review. Refuse promotion from shared conversations, helpers, check-ins and a brain's own tools. Cover MEMORY.md, TOOLS.md and skills too: a brain writing there from a private conversation proposes a change. Support taking a promotion back, and say what Git or the hive already has.

**Pass** — correct a preference, start a new chat, inspect its source, forget it and rebuild. A history review cannot silently reintroduce the rejected preference.

**Promotion check** — an unreviewed item, a changed item and an item edited by a brain are absent from a group prompt, the Git index, the hive and an export. After promotion they appear exactly where the preview said. A brain cannot promote through a tool, a shell command or by editing the file. The same operation and preview exist in chat, CLI and dashboard.

### 03D · Offer project discovery

After birth offer a skippable read-only survey. Respect exclusions and permissions. Propose PROJECT.md for purpose, structure, commands and conventions, and DECISIONS.md for dated choices with evidence. Review a diff before writing. Refresh changed sections on request, preserve manual edits and handle ordinary non-code folders.

**Pass** — run on a code fixture and a client-document fixture. Skip, accept and refresh all work. No secret fixture, invented command or unsupported decision reaches portable files.

**Tests** — test_workspace.py, test_chats.py, test_learning.py, test_history_review.py, test_growth.py and new test_knowledge.py.

**Rollback** — switch context assembly back to compatible readers, retain reviewed Markdown and rebuild disposable indexes. Demonstrate sections 01–03 together before enabling new defaults.
