# Proposal 02 · Skills the agent writes itself

**Status:** proposal · **Source:** Hermes Agent (Nous Research, MIT, Python) · **Written:** 24 December 2026

## The idea

After a complex task, Hermes writes a skill (a reusable recipe) on its own and improves it each time it uses it. Its skills
follow the open agentskills.io format, so they can move between agents.

## What mishmish does today: most of this already exists

- `src/mishmish/skill_growth.py`: a lesson that "worked in enough separate pieces of work" is offered as a draft skill, with
  the whole text, what it would replace and what it may do. Nothing exists before the owner says yes. Versions are kept and a
  skill can be turned off or rolled back (CHANGELOG entry of 22 December 2026, `mishmish skills grow`).
- `src/mishmish/evidence.py` and `experience.py` decide when a lesson really helped (checked work followed it, or the owner said so).
- `create_skill` and `use_skill` tools exist (`skills.py`). Proposed skills from the brain wait for review (`knowledge.py`).

So the gap with Hermes is not "can it write skills" but two smaller things:

1. **Improving a skill during use.** mishmish keeps versions, but a change to an approved skill is a new draft the owner must
   approve. Hermes edits as it goes.
2. **The file format.** mishmish skills are `SKILL.md` folders (see `builtin_skills/voice-messages/SKILL.md`). Whether they
   match the agentskills.io format exactly hasn't been checked.

## Proposed design

1. Check mishmish's `SKILL.md` against the agentskills.io format and close any gap, so skills can be imported from and
   exported to other agents (Claude Code, Hermes and others use the same idea).
2. Keep the owner's approval for every change. Add a "suggested edit" that the brain can attach to a skill after a run where
   the skill's steps didn't match what was done, shown as a diff on the Skills page.

Files: `skills.py`, `skill_growth.py`, `dashboard_actions.py` (diff view), tests in `tests/test_skills*.py`.

## Effort

One day to check and align the format. Two days for suggested edits.

## Risks

- Letting skills change without review would undo the trust work in sections 02 and 08. Don't.
- A shared format invites importing skills from strangers. Imported skills must stay off until read, as hive skills are today.

## Open questions

- Is agentskills.io stable and widely used enough to follow?
- Do users ever turn lessons into skills today, or is the feature unused?

## Case against

mishmish already does the valuable part, and does it more carefully than Hermes (proof before a skill is offered, owner
approval, versions). Self-editing skills is the part mishmish rejected on purpose. More work here adds to the feature count
of a project that already has too many features for one maintainer.

**Verdict:** mostly already there. Only the format check is worth a day.
