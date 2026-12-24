# Proposals

Ideas borrowed from other agent projects (Hermes Agent, Pi, OpenClaw), checked against mishmish's `main` as of 24 December 2026
(commit `e8f3b99`). Nothing here is built or decided. Each file has the idea, its source, what mishmish already does with file
paths, a design, effort, risks, open questions and a **case against**, so it can be challenged.

## Ranked by value for "missions that prove they're done"

| Rank | Proposal | Verdict in one line |
|---:|---|---|
| 1 | [05 · Sessions as a tree, rewind a failed step](05-session-tree-rewind.md) | Fits missions-plus-proof best; start with the cheap version (retry with the failing check's output) and measure. |
| 2 | [03 · One chat gateway for every project](03-one-gateway-for-all-projects.md) | Most useful for daily life with several projects; about a week; do it after the core is solid. |
| 3 | [07 · Pi as an optional engine for local models](07-pi-as-local-engine.md) | Doable as one adapter; approvals need a TypeScript add-on; keep mishmish's own loop. |
| 4 | [06 · Fewer tools in the prompt](06-smaller-tool-set.md) | Measure tokens per turn first; do it only if tool schemas are a large share. |
| 5 | [02 · Skills the agent writes itself](02-self-written-skills.md) | Mostly exists already (`skill_growth.py`); only a format check against agentskills.io is worth a day. |
| 6 | [01 · One script that calls many tools](01-script-tool-calls.md) | Helps only API and local brains, never Claude Code or Codex; low priority. |
| 7 | [04 · Model layer by wire format](04-model-layer-by-wire-format.md) | Half there already (OpenAI-compatible route); a cleanup with little user value now. |

## Already in mishmish, so not proposed

- Lessons that become skills after proof, with owner approval and versions (`skill_growth.py`, `evidence.py`).
- Retrying a mission task from Git copies of earlier results (`mission_runner.py`).
- Local models through any OpenAI-compatible server (`providers/openai_provider.py`).

## Sources

- Hermes Agent, Nous Research, MIT: <https://pypi.org/project/hermes-agent>
- Pi, Earendil, MIT: <https://github.com/earendil-works/pi>, RPC mode docs in `packages/coding-agent/docs/rpc.md`
- Pi with Ollama: <https://docs.ollama.com/integrations/pi.md>
- OpenClaw: a personal assistant reached through many chat apps from one gateway
