# Proposal 07 · Pi as an optional third engine for local models

**Status:** proposal · **Source:** Pi coding agent (Earendil, MIT, TypeScript, Node 22.19 or newer) · **Written:** 24 December 2026

## The idea

mishmish already runs two outside programs as engines, Claude Code and Codex. Add Pi as a third, mainly for local models
through Ollama, so local work gets a maintained coding loop. mishmish keeps missions, checks, approvals and channels. Pi is
only the worker.

## What Pi offers to a host program

- Modes: interactive, print and JSON for automation, RPC for control, and a TypeScript SDK.
- RPC: `pi --mode rpc --no-session`, JSON lines over stdin and stdout. Commands include `prompt`, `steer`, `follow_up`,
  `abort`, sessions (`new_session`, `switch_session`, `fork`, `get_tree`) and `set_model`. Text streams as `message_update`
  events; `agent_settled` says Pi won't continue on its own.
- Ollama: `ollama launch pi`, or a provider entry with API type `openai-completions` and base URL `http://localhost:11434/v1`.
- No built-in permission system: Pi "runs with the permissions of the user and process that launched it". Isolation is left to
  extensions, Docker or similar.

## What mishmish does today

- Program engines: `providers/codex_backend.py` (about 340 lines) and `providers/claude_code.py` (about 520 lines), each with
  `build_command(...)` and `run_turn(prompt, state, channel, emit)`, plus per-mode permission flags.
- Engine list and wiring: `brains.py` (`KINDS`, `PROGRAMS`, detection, labels), `providers/__init__.py` (`make_provider`),
  `router.py` (choice and failover), `presets.py` (Private allows only models Ollama lists as running).
- Local models today: Ollama through `openai_provider.py` and mishmish's own loop in `agent.py`. Legume mode (`legume.py`)
  also uses that loop and enforces its tool limits in code.

## Proposed design

1. `providers/pi_backend.py`: start `pi --mode rpc`, send `prompt`, map events to mishmish's `emit` (text, tool use, done),
   keep Pi's session id in the brain state for resume, `abort` on `/stop`.
2. `brains.py`: add `pi` to `KINDS` and `PROGRAMS`, detect it with `shutil.which("pi")`, label "Pi (local)".
3. Approvals: Pi has none, so
   - free mode: run as is;
   - careful and strict: either run Pi with only read tools, or ship a small Pi extension (TypeScript) that sends each
     write and shell call to mishmish over the RPC extension-UI channel and waits for Allow or Deny, mapped onto
     mishmish's existing approval bridge (`approval_bridge.py`).
4. Private preset: allow Pi only when its provider is Ollama on this computer.
5. Keep the homemade loop. It also runs the Claude and OpenAI API-key brains, and legume mode depends on it to block
   commands and file changes in code.

Files: new `providers/pi_backend.py`, new `extensions/pi-approvals/` (TypeScript, if approvals are wanted), `brains.py`,
`providers/__init__.py`, `presets.py`, `help.py`, README brains table, tests with a fake `pi` program like the fake Codex in
`tests/test_auth_backends.py`.

## Effort

Two to three days for the adapter in free or read-only mode. Three to five more for the approvals extension and its tests.

## Risks

- A second runtime: Node 22 or newer on top of Python makes installing heavier, especially on Windows.
- Pi's RPC and extension APIs move fast. Pin a version and test against it.
- Local models don't call tools better inside Pi. Results depend on the model.
- Without the approvals extension, careful mode can't be honest with Pi. It must refuse rather than pretend.

## Open questions

- Is anyone asking for a better local coding loop, or is local use mostly legume mode and Private chat?
- Could the approvals extension be offered upstream to Pi, so it isn't mishmish's to maintain?

## Case against

It adds a third outside program to keep up with, for the smallest group of users (people coding with local models). Pi
doesn't remove mishmish's own loop, so nothing gets simpler. The approvals gap means the safe modes need new TypeScript code
in a Python project.

**Verdict:** doable and fits the "many engines, one agent" story, but only worth it if local coding is a real use case.
