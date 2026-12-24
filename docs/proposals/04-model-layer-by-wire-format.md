# Proposal 04 · Build the model layer on a few wire formats

**Status:** proposal · **Source:** Pi (`pi-ai` package, Earendil, MIT, TypeScript) · **Written:** 24 December 2026

## The idea

Pi's `pi-ai` is a "unified multi-provider LLM API (OpenAI, Anthropic, Google, etc.)". Providers are described by the API they
speak: Ollama's setup for Pi, for example, declares the provider with API type `openai-completions` and a base URL. A new
provider is then a line of config, not new code.

## What mishmish does today: half of this already exists

- `src/mishmish/providers/__init__.py`, `make_provider`: two wire formats are coded, Anthropic Messages
  (`anthropic_provider.py`) and OpenAI Chat Completions (`openai_provider.py`).
- Ollama, vLLM, OpenRouter and any OpenAI-compatible server already go through `openai_provider.py` with a different
  `base_url` (README, "Brains: sign-in and API keys"). Local brains are built this way (`kind == "ollama"`).
- What is missing: a list of provider entries in config (name, wire format, base URL, key name, models), Google's format,
  OpenAI's newer Responses format, and a catalog of model limits (context window is hard-coded for Anthropic in
  `providers/__init__.py`).

## Proposed design

1. A `providers` table in the computer-level settings: `{name, api: anthropic-messages | openai-completions, base_url,
   key_env, models}`. `brains.py` reads it instead of fixed `KINDS` for API brains.
2. Keep the two existing provider classes. Add a third format only when a real user needs it.
3. Store each model's context window and price in the same table, so `budgets.py` and the Economy preset (`presets.py`)
   stop guessing.

Files: `providers/__init__.py`, `brains.py`, `presets.py`, `budgets.py`, `brain_cli.py`, dashboard Brains page, tests.

## Effort

Two to three days.

## Risks

- `KINDS` is used across brains, router, presets and the dashboard. Changing it touches the brain chain, which is the most
  tested and most fragile part.
- Prices and windows go stale. Pi refreshes its catalog from its website; mishmish would need the owner to keep it current.

## Open questions

- Who asks for a provider that isn't OpenAI-compatible today?
- Should the catalog ship with mishmish or be fetched?

## Case against

The main engines are Claude Code and Codex, which bring their own model handling. API brains are a side path, and the
OpenAI-compatible route already covers almost every local or hosted model. This is a cleanup that makes the code nicer
without changing what a user can do.

**Verdict:** low value now. Revisit if people ask for Gemini or other non-compatible APIs.
