# Proposal 05 · Sessions as a tree, so a failed step can go back and retry

**Status:** proposal · **Source:** Pi (coding agent, Earendil, MIT, TypeScript) · **Written:** 24 December 2026

## The idea

Pi keeps a session as a tree rather than a line. Its RPC mode lists `fork`, `clone` and `get_tree` among its session commands:
you can go back to an earlier point, branch from it, and keep both branches. For mishmish the value is in missions: when a step
fails its check, retry from the point before the step went wrong, with what was learned, instead of from the start or from a
polluted conversation.

## What mishmish does today

- Chats are a line of messages per channel (`sessions/*.json`). A closed chat is archived and can be reopened
  (`chats.py`), but not branched.
- Missions already retry at the task level, not the conversation level (`mission_runner.py`): "a finished task is never
  repeated, and one that failed is tried once more only because the owner asked." Each task starts from the results of the
  tasks before it, in a Git copy, so the project itself never changes.
- Tracked work keeps a journal of what was about to happen and what happened (`work_journal.py`), checkpoints across brain
  handoffs (`handoff.py`, section 04C), and a check decides "done" (`verify.py`, `checks.py`).

So mishmish already rewinds the **files** (Git copies) and the **task**. What it doesn't keep is the **conversation** of an
attempt as a branch you can return to.

## Proposed design

1. Each attempt of a tracked task records the id of its parent attempt and the message index it branched from
   (`work_schema.py`, `tasks.py`).
2. On a failed check, `mission_runner.py` can start the next attempt from the last good point: the parent attempt's history up
   to the step before the first failing tool call, plus a short note of what failed and the check's output.
3. The Work page shows attempts as a small tree, with the check result on each branch.
4. Engines: works directly for the homemade loop. For Claude Code and Codex, start the new attempt with `--resume` of the
   parent session where the program supports it, otherwise with a summary (as `handoff.py` does today).

Files: `work_schema.py`, `tasks.py`, `work_runner.py`, `mission_runner.py`, `handoff.py`, `work_view.py`, dashboard Work
page, tests in `tests/test_*mission*` and `tests/test_*work*`.

## Effort

Four to six days, mostly schema migration (the task store is versioned and upgrades one way) and the engine differences.

## Risks

- Another one-way upgrade of the task store, after several in December.
- Claude Code and Codex session formats are theirs and can change.
- "The last good point" is a guess. A wrong guess repeats the mistake.

## Open questions

- How often do mission steps fail in practice, and does a retry from scratch already succeed?
- Is a cheaper version enough: retry from scratch with the failing check's output added to the prompt?

## Case against

The cheaper version gets most of the value for a fraction of the work, and mishmish already rewinds files with Git copies.
A conversation tree mostly helps when attempts are long and expensive, which isn't measured yet.

**Verdict:** fits the missions-plus-proof story well, but start with the cheaper version and measure.
