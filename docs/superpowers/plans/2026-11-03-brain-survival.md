# Brain Survival Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. The owner chose to run everything in one session, without pausing, with one commit per release.

**Goal:** mishmish never goes dead when a brain runs out, can move work between brains and programs with the owner's say, and keeps learning from delegated work.

**Architecture:** A `Router` owns brain choice for each turn: it resolves the chain, applies the switch mode, reads usage and classifies failures. `Agent` keeps the turn loop and asks the router which brain runs. Failure classes, usage readers, handoff notes, legume mode and delegation each live in their own module.

**Tech Stack:** Python 3.10+, stdlib, the existing `anthropic` and `openai` SDKs, the `codex`, `claude` and `ollama` programs. pytest with fake CLIs.

**Spec:** `docs/superpowers/specs/2026-11-02-brain-survival-design.md`

## Global Constraints

- Python 3.10+, no new heavy dependencies. Works on macOS, Linux and WSL; keep `install.ps1` working.
- Tests use fakes, no keys and no network. No real usage data, tokens or emails in fixtures.
- A committed `config.json` must never choose the chain, commands, URLs, accounts or switch mode.
- A switch is never silent. No automatic hopping between accounts of one kind. Nothing is delegated without a request or approval.

## Review Focus

1. A session file written by the old version loads and keeps working.
2. A heartbeat in legume or floor state must not alert on every beat or report a skipped check as passing.
3. A proposal or approver that fails, times out or has nobody to answer falls back to the safe behaviour for that mode.
4. Codex log files that are missing, malformed or stale become "unknown", or a past window, and never crash a turn.
5. A hostile lesson from a helper can't overwrite a trusted lesson or reach the hive.

---

## Files

| File | Responsibility |
| --- | --- |
| `failures.py` | `BrainFailure`, `classify()` |
| `homestore.py` | computer-level state: consent, cooldowns, usage, spend, accounts |
| `usage.py` | usage readers, thresholds, forecast |
| `brains.py` | `BrainSpec`, chain resolution, health, provider construction |
| `router.py` | per-turn brain choice, switch mode, retries, messages |
| `handoff.py` | neutral log, handoff note, last words |
| `legume.py` | caretaker tools and prompt, queue, floor reply, Ollama checks and setup |
| `brain_cli.py` | `mishmish brain ...`, `/brain`, status lines, drill, doctor |
| `providers/claude_code.py` | Claude Code backend and lockdown proof |
| `accounts.py` | account folders, env per account, login |
| `delegate.py` | proposals, helper run, brief, learning, routing record |

## Tasks

### Task 0: safer chat defaults
Unset Telegram and Discord modes run in `careful`; explicit modes stay. Test: spec §14 item 11.

### Release 1: "Never dead"
- Task 1: failure classes, including Codex and SDK errors. Test: every class from fake errors.
- Task 2: session store with state per brain, reading old files, and the neutral log. Test: old files load; two brains keep separate state.
- Task 3: home store, chain, consent, switch mode config, private patterns. Test: committed config can't change any of it.
- Task 4: router and floor; startup never raises. Test: spec §14 items 1, 4.
- Task 5: legume mode, queue, Ollama setup. Test: spec §14 item 3.
- Task 6: Codex usage, warnings, forecast, 95% switch, last words. Test: spec §14 item 2.
- Task 7: `status`, `brain`, drill, login checks, API-key brains with caps. Test: spec §14 item 10.
- Commit Release 1.

### Release 2: "More brains"
- Task 8: `ClaudeCodeBackend`, lockdown flags, env scrubbing, version gate, usage events. Test: spec §14 items 7, 8, plus an opt-in live proof.
- Task 9: accounts, one-tap choice. Test: spec §14 item 5.
- Task 10: per-brain models, cheaper-model step, free check-ins.
- Commit Release 2.

### Release 3: "Delegation"
- Task 11: helper run, `/delegate`, approval route, stop. Test: spec §14 item 6.
- Task 12: learning from delegated work, skill proposals, routing record. Test: spec §14 item 13.
- Task 13: proposals from task and usage; docs.
- Commit Release 3.
