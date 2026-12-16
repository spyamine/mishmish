# 08 · Verified learning and brain selection

**Prerequisite** — 07. **Outcome** — show which lesson helped, correct one that failed and explain a provider choice without exceeding consent.

### 08A · Measure reuse

Connect learning.py and experience.py to verification evidence. Record lesson version, task reference, applied procedure, result, date and user correction. Distinguish retrieval from actual application. Deduplicate evidence by attempt and lesson version. Keep uncertain outcomes separate and flag contradictory or stale entries.

**Pass** — retrieving a lesson ten times produces zero verified uses. One confirmed successful application counts once. A correction supersedes old evidence without erasing history.

### 08B · Promote skills and revise growth

Propose a reusable skill after repeated independent successes. Show examples, scope, permissions and a full diff. Require review before activation or sharing, preserve quarantine and never overwrite an existing skill silently. Reward verified usefulness and accepted contributions. Preserve prior earned progress and show why a level changed.

**Pass** — repeated retries cannot farm XP. Rejecting a proposal leaves installed skills unchanged. A failed skill can be disabled and restored to an earlier reviewed version.

### 08C · Introduce brain presets

Implement deterministic selection in brains.py and router.py. Filter by consent, permitted accounts, privacy, capabilities and availability first. Apply Auto, Best, Economy or Private ranking within those limits. Respect explicit pins, chain order constraints and switch modes. Private allows only verified local processing, including learning, transcription and fallback. Explain abstention when no eligible route exists. Keep existing behavior for unset presets.

**Pass** — table-driven cases cover local outage, unknown cost, pinned account, no consent, exhausted quota, unavailable tools and cross-provider handoff. A Private fixture makes no outbound processing calls.

### 08D · Evaluate before changing defaults

Replay synthetic tasks against existing and proposed routing. Measure verified completion, incorrect repeats, unresolved handoffs, known cost, latency and selection reasons. Separate missing data from zero. Use prior success only with sufficient comparable evidence and retain deterministic tie-breaking. Add a settings explanation, optional diagnostics and simpler limited-mode wording. Keep advanced controls accessible.

**Pass** — publish a reproducible comparison in the progress log. Require zero consent violations, no duplicated side effects in recovery fixtures and no reduction in verified completions on the fixed suite before changing any default. If the comparison is inconclusive, leave ranking opt-in.

**Tests** — test_growth.py, test_learning.py, test_history_review.py, test_brain_chain.py, test_brain_survival.py, test_quota_refresh.py and new test_routing_evaluation.py.

**Rollback** — disable experimental ranking and rewards. Preserve existing privacy constraints, acquired evidence, prior progress and reviewed skill versions.
