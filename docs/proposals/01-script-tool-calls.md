# Proposal 01 · Let the brain write one script that calls mishmish's tools

**Status:** proposal, nothing built · **Source:** Hermes Agent (Nous Research, MIT, Python) · **Written:** 24 December 2026

## The idea

Today every tool call is one round trip: the brain asks for `read_file`, mishmish runs it, the whole result goes back into the
context, the brain asks for the next call. A data job with twenty small steps costs twenty turns and fills the context with
intermediate output nobody needs.

Hermes Agent lets the model write one short Python script that calls the agent's tools as functions. The script runs, the
tools run inside it, and only what the script prints comes back to the model. Twenty steps become one turn and one small result.

## Where it comes from

- Hermes Agent's PyPI page describes running "Python scripts that call tools" alongside subagents and its terminal backends.
- Anthropic and others describe the same pattern as programmatic tool calling.
- License: Hermes is MIT. This proposal reuses the idea, not code. If code were copied, keep its MIT notice.

## What mishmish does today

- The agent loop (`src/mishmish/agent.py`, `max_steps` 60) runs one tool call per step for API and local brains.
- Tools are defined as `Tool(...)` objects in `src/mishmish/tools.py` and a few other modules (about 30 in all).
- `bash` already lets a brain run a script, but that script can't call mishmish's own tools (notify, record_lesson, read with
  the permission checks of `permissions.py`), so it bypasses the safety layer instead of going through it.
- With Claude Code and Codex as engines, their own loops decide; mishmish can't change how they batch calls.

## Proposed design

1. A new tool `run_script(code: str, timeout: int)` for the homemade loop only.
2. The script runs in a child Python process with a tiny client module (`mishmish_tools`) whose functions send JSON lines back
   to the parent over stdin/stdout. The parent runs each call through the same `ToolBox.run` path, so every permission,
   approval and safety rule applies call by call.
3. Only the script's stdout (capped, like `bash` output today) returns to the model.
4. Allowed only in modes where `bash` is allowed. Never in legume mode or for guests.

Files: new `src/mishmish/script_tool.py`, small changes in `tools.py` (register), `safety.py` / `permissions.py` (one rule),
`help.py`, tests in `tests/test_script_tool.py`.

## Effort

Two to three days, most of it on the call bridge and on approvals that pause a running script.

## Risks

- An approval in the middle of a script: the script must block while the owner decides, and time out cleanly.
- Small local models write broken scripts more often than they make broken single calls.
- Output from one call no longer passes through the model, so a hostile web page read inside a script reaches the next call
  without the model ever seeing it. Keep `web_fetch` out of scripts at first.

## Open questions

- Is the gain real for mishmish's usual jobs (code work), or mostly for data jobs?
- Should missions be allowed to use it, given that mission steps must be checked?

## Case against

The engines that matter most for mishmish, Claude Code and Codex, never use this tool: they run their own loops. It only
helps the API and local brains, which are the minority path. For the missions-plus-proof pitch it changes nothing a user
sees. It also widens the attack surface of the permission layer for a speed gain that hasn't been measured.

**Verdict:** worth trying only after measuring how many turns real jobs take on API brains. Low priority.
