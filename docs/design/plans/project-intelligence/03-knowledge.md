# 03 · Knowledge and project understanding

**Prerequisite** — 02. **Outcome** — ask what Mishmish knows, see why, correct it and control where it applies.

### 03A · Catalog existing sources

Create knowledge.py adapters for identity, personal facts, project facts and expertise. Map templates, daily notes, learning.py, experience.py, history_review.py and skills.py. Give each item a stable identifier, source reference, scope, author or origin, review status and dates. Treat handoff notes as temporary execution context. Keep Markdown authoritative. Add a private rebuildable index only if retrieval measurements justify it.

**Pass** — catalog a legacy fixture without rewriting it. Editing, removing and reloading a file changes the catalog. Unreviewed or quarantined material cannot become trusted instructions.

### 03B · Build bounded context

Extract prompt assembly from workspace.py incrementally. Preserve stable identity and operating instructions. Select relevant knowledge within a configurable budget after filtering by scope. Deduplicate recalled lessons, daily notes and handoff text. Add diagnostics for selected sources and omitted items without logging private bodies. Retain provider-native history and reload edits between steps.

**Pass** — snapshot prompts for new, mature, remote and limited local sessions. A private marker never appears outside its permitted scope. Large fixtures respect the retrieval budget and preserve the active objective.

### 03C · Give the owner control

Add shared list, explain, correct, forget and promote operations to chat, CLI and dashboard Knowledge. Show a preview before cross-scope promotion. Support undo of ordinary edits and explain the limits of removal from old chat logs, backups and Git. Invalidate derived copies and prevent automatic relearning from the same rejected source. Keep old commands working.

**Pass** — correct a preference, start a new chat, inspect its source, forget it and rebuild. A history review cannot silently reintroduce the rejected preference.

### 03D · Offer project discovery

After birth offer a skippable read-only survey. Respect exclusions and permissions. Propose PROJECT.md for purpose, structure, commands and conventions, and DECISIONS.md for dated choices with evidence. Review a diff before writing. Refresh changed sections on request, preserve manual edits and handle ordinary non-code folders.

**Pass** — run on a code fixture and a client-document fixture. Skip, accept and refresh all work. No secret fixture, invented command or unsupported decision reaches portable files.

**Tests** — test_workspace.py, test_chats.py, test_learning.py, test_history_review.py, test_growth.py and new test_knowledge.py.

**Rollback** — switch context assembly back to compatible readers, retain reviewed Markdown and rebuild disposable indexes. Demonstrate sections 01–03 together before enabling new defaults.
