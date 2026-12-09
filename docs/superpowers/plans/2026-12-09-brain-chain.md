# Your own brain chain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner names an ordered list of brains (accounts included); mishmish moves down it by itself in code, keeps the
model level, shows it in the status line, and can be set up by talking to it, in the terminal or on Telegram.

**Architecture:** A new `brains.chain` setting replaces the automatic chain in `brains.resolve_chain`, with one `BrainSpec`
per named account. The router tells entries apart by `session_key` instead of `name`, and behaves as `auto` whenever a
list is set. A `brains.level` setting picks everyday or strong for every brain, with default model pairs from a new
`levels.py`. A new `chat_settings.py` gives the brain `change_settings` / `show_settings` / `undo_settings_change`
tools over an explicit allow-list, records each change, and the agent's protected-settings guard keeps recorded changes.

**Tech Stack:** Python 3.10+, pytest (run with the project's venv: `.venv/bin/python -m pytest -q -p no:cacheprovider`),
the dashboard's single page `src/mishmish/assets/dashboard.html`.

**Spec:** `docs/superpowers/specs/2026-12-09-brain-chain-design.md`

## Global Constraints

- Run tests with `.venv/bin/python -m pytest …` (the system python can't import `tests.test_brain_survival`).
- Known failure before this work: `tests/test_dashboard_parity.py::test_a_local_brain_is_set_up_with_the_same_steps`
  ("task didn't finish") fails on this computer on `main`. Leave it; don't count it against a task.
- With `brains.chain` unset, every existing behaviour and test stays as it is (`test_never_hops_to_another_account_by_itself`,
  `test_each_kind_appears_once_in_the_chain`, the ask-mode tests).
- `brains` lives in `config.local.json` only; a project's committed `config.json` can't set `chain` or `level`.
- Default model pairs (only when `brains.level` is set and the owner's own model for that level is empty):
  claude_code `sonnet` / `opus`; codex and openai: newest `gpt-*-sol` / `gpt-*-astra`, fallback `gpt-6.2-sol` /
  `gpt-6.2-astra`; anthropic `claude-sonnet-5-5` / `claude-opus-5-5`.
- Switch lines keep the garden voice: `🌿 …`. Account names appear as `brains.key_label`, e.g. `Claude Code (bberry)`.
- Every new command, option and setting gets its place on the dashboard in the same task (`CLI_COVERAGE` in
  `dashboard.py`; `tests/test_dashboard_parity.py` enforces it).
- New local files go in `PRIVATE_PATTERNS` (`workspace.py:58`) so they never travel with the project.
- Work on a branch `brain-chain`; commit after each task only if the owner said commits are fine.

## Review Focus

1. **An account in the list that was renamed or removed later.** Rename: the list follows the new name in every recent
   project and in the computer's shared settings. Removed: the entry is skipped by `resolve_chain`, nothing crashes.
   (Task 1 tests.)
2. **A bare account name that two kinds share** (`work` for Codex and Claude Code, or `default`): refused with
   "Say claude_code@work or codex@work". (Task 1 test.)
3. **A list where nothing can answer** (only `spyamine`, or only uninstalled programs): refused, the old list kept.
   (Task 1 test.)
4. **Codex's model list missing or unreadable** (`models_cache.json` absent, not JSON, no `models` key): the fallback
   names are used, no exception reaches the chat or the status line. (Task 3 test.)
5. **A setting value of the wrong type from the chat** (`brains.switch_percent: "lots"`, `heartbeat.enabled: "yes"`):
   refused with the expected type, nothing written. (Task 5 test.)

---

### Task 1: A list of brains, accounts included

**Files:**
- Modify: `src/mishmish/brains.py` (`_spec`, `resolve_chain`, `main_kind`, new helpers)
- Modify: `src/mishmish/brain_cli.py` (`set_chain`, `clear_chain`, `chain_text`, `_claude_identity`, `chat_command`, `CHAT_USAGE`)
- Modify: `src/mishmish/accounts.py:125-184` (`rename` updates lists)
- Modify: `src/mishmish/cli.py:1313-1316` (`brain chain` action), `cli.py` `cmd_brain`
- Modify: `src/mishmish/workspace.py:78-94` (`DEFAULT_CONFIG["brains"]["chain"] = None`)
- Modify: `src/mishmish/dashboard.py` `CLI_COVERAGE["brain"]["chain"] = "/api/brains/chain"` and the route table loop
  (`"chain"` added), `dashboard_actions.brain_action` (`"chain"`: `entries` list, or `off: true`)
- Create: `tests/test_brain_chain.py`

**Interfaces:**
- Produces, in `brains.py`:
  - `def chain_setting(ws: Workspace) -> list[str] | None` — the stored list, or None when unset/empty.
  - `def parse_entry(entry: str) -> tuple[str, str | None]` — `"claude_code@bberry"` → `("claude_code", "bberry")`,
    `"codex"` → `("codex", None)`.
  - `_spec(ws, name, kind, role, cap=None, account: str | None = None) -> BrainSpec` — `account=None` keeps today's
    `account_for(ws, kind)`.
  - `resolve_chain(ws)`: when `chain_setting(ws)` is set, one spec per entry in order, first entry role `"main"`, others
    `"backup"` / `"api"` / `"worker"` / `"legume"`; entries whose program isn't installed, whose account folder no
    longer exists (`accounts.all_accounts`), or API kinds without a cap are skipped; blocked names still filtered; no
    consent check (naming it is the consent). Legume/worker only when named. Unset: today's code, untouched.
  - `main_kind(ws)`: the first entry's kind when a list is set.
- Produces, in `brain_cli.py`:
  - `def set_chain(ws: Workspace, entries: list[str]) -> str` — resolves bare account names (unique across
    `accounts.ENV_VAR` kinds), drops accounts that can't help with one reason line each, refuses an empty result with
    `ValueError("Nothing in that list can answer: …")`, saves `{"brains": {"chain": None}}` then the list, sets
    `homestore.set_consent(kind, True)` for programs named, adds the vendor-terms line once
    (`homestore.once("notice", "account_hopping")`) when two entries share a kind, ends with `chain_lines(ws)`.
  - `def why_unusable(ws, kind: str, account: str, earlier_emails: dict[str, str]) -> str | None` — `"not signed in"`,
    `"has the same email as g-account, so it shares its limits"`, `"has no plan"` (Claude Code with
    `auth == "claude.ai"` and no plan), `"isn't installed"`, `"has no monthly cap (mishmish brain add anthropic --cap
    20)"` for an API kind without one, or None. (The line printed is `"{account or label} {reason}"`.)
  - `def clear_chain(ws) -> str`; `def chain_text(ws) -> str`.
  - `_claude_identity` also returns `"auth": data.get("authMethod")`.
  - `chat_command`: `/brain chain` (show), `/brain chain off`, `/brain chain A B C`.
- Produces, in `accounts.rename`: entries `kind@old` become `kind@new` in each recent project's own `brains.chain`
  and in `homestore.computer_brains()["chain"]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_brain_chain.py`, with a `team` fixture: `provider`
  `claude_code`; `brains.program_path` → `/fake/<p>`; `legume.installed_models` → `{"qwen2.5:3b": 1000}`;
  `usage.read_codex` → None; accounts `g-account`, `bberry`, `spyamine` added for claude_code; `brain_cli.identity`
  patched to `{("claude_code","default"): {"email":"me@x","plan":"pro","auth":"claude.ai"}, ("claude_code","g-account"):
  same as default, ("claude_code","bberry"): {"email":"b@x","plan":"pro","auth":"claude.ai"},
  ("claude_code","spyamine"): {"email":"s@x","auth":"claude.ai"}, ("codex","default"): {"email":"c@x","plan":"plus"}}`;
  `brain_cli.login_ok` → True; a `Router` whose factory returns `FakeBackend`s keyed by `spec.session_key` and records
  `(spec.session_key, spec.model)`; returns `(agent, made, seen)`.

```python
def keys(ws): return [s.session_key for s in brains.resolve_chain(ws)]

def test_a_list_with_accounts_becomes_the_chain(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    assert keys(ws) == ["claude_code@g-account", "claude_code@bberry", "codex"]

def test_accounts_that_cannot_help_are_left_out_and_named(team, ws):
    text = brain_cli.set_chain(ws, ["claude_code@g-account", "claude_code", "claude_code@spyamine", "codex"])
    assert "default has the same email as g-account" in text and "spyamine has no plan" in text
    assert keys(ws) == ["claude_code@g-account", "codex"]

def test_an_ambiguous_bare_name_asks_which_kind(team, ws):
    accounts.add("codex", "work"); accounts.add("claude_code", "work")
    with pytest.raises(ValueError, match="claude_code@work or codex@work"):
        brain_cli.set_chain(ws, ["work"])

def test_a_list_where_nothing_can_answer_is_refused(team, ws):
    with pytest.raises(ValueError, match="Nothing in that list can answer"):
        brain_cli.set_chain(ws, ["claude_code@spyamine"])
    assert brains.chain_setting(ws) is None

def test_legume_only_when_named(team, ws):
    brain_cli.set_chain(ws, ["g-account", "codex"])
    assert all(s.role != "legume" for s in brains.resolve_chain(ws))
    brain_cli.set_chain(ws, ["g-account", "legume", "codex"])
    assert keys(ws)[-1] == "legume"          # the caretaker still goes last

def test_off_goes_back_to_the_automatic_chain(team, ws):
    brain_cli.set_chain(ws, ["g-account"]); brain_cli.clear_chain(ws)
    assert brains.chain_setting(ws) is None and keys(ws)[-1] == "legume"

def test_the_vendor_note_is_said_once(team, ws):
    assert "terms" in brain_cli.set_chain(ws, ["g-account", "bberry"])
    assert "terms" not in brain_cli.set_chain(ws, ["bberry", "g-account"])

def test_renaming_an_account_renames_it_in_the_list(team, ws, monkeypatch):
    monkeypatch.setattr(auth, "sign_out", lambda *a: True)
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    accounts.rename(ws, "claude_code", "bberry", "b2")
    assert brains.chain_setting(ws) == ["claude_code@g-account", "claude_code@b2", "codex"]

def test_a_removed_account_is_skipped(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    shutil.rmtree(accounts.folder("claude_code", "bberry"))
    assert keys(ws) == ["claude_code@g-account", "codex"]

def test_a_committed_config_cannot_set_the_list(team, ws):
    (ws.root / "config.json").write_text(json.dumps({"brains": {"chain": ["codex"]}})); ws.reload()
    assert brains.chain_setting(ws) is None

def test_the_chat_sets_and_clears_the_list(team, ws):
    brain_cli.chat_command(ws, "/brain chain g-account bberry codex")
    assert brains.chain_setting(ws) == ["claude_code@g-account", "claude_code@bberry", "codex"]
    brain_cli.chat_command(ws, "/brain chain off")
    assert brains.chain_setting(ws) is None
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_brain_chain.py` — Expected: FAIL
  (`set_chain` not defined).
- [ ] **Step 3: Implement** the Interfaces above. Store entries normalised as `kind` or `kind@account` (`codex@default`
  is stored as `codex`). Add the `chain` CLI action (`mishmish brain chain [off|ENTRY…]`), the `CHAT_USAGE` line
  `/brain chain A B C        use only these brains, in this order (off = automatic)`, and the dashboard action and
  `CLI_COVERAGE` entry so the parity test keeps passing.
- [ ] **Step 4: Run** the new file plus `tests/test_more_brains.py tests/test_brain_survival.py tests/test_dashboard_parity.py`
  — Expected: all pass except the known failure.
- [ ] **Step 5: Commit** `git commit -m "Let the owner choose the list of brains, accounts included"`

### Task 2: Moving down the list in code, and coming back

**Files:**
- Modify: `src/mishmish/router.py` (`choose`, `expected`, `on_failure`, `_announce`, module docstring)
- Modify: `src/mishmish/agent.py:367` (`resume`), `agent._offer_accounts`
- Modify: `src/mishmish/brains.py` module docstring (accounts hop only when the owner's list says so)
- Test: `tests/test_brain_chain.py`

**Interfaces:**
- Consumes: `brains.chain_setting`, `resolve_chain` from Task 1.
- Produces: `brains.effective_mode(ws) -> str` — `"auto"` when `chain_setting(ws)` is set, else `mode(ws)`; used by
  `Router.choose` and `Router.expected`. `turn.tried` and `turn.attempts` hold `spec.session_key`.

- [ ] **Step 1: Write the failing tests** (use `team`; `brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])` first;
  `out = BrainFailure("limit", "out", retry_at=time.time() + 3600)`; `lines(agent, text, **kw)` collects `brain` events).

```python
def test_running_out_moves_down_the_list_in_the_same_turn(team, ws):
    agent, made, seen = team
    made["claude_code@g-account"].script = [out]; made["claude_code@bberry"].default = "from bberry"
    said = lines(agent, "hi")
    assert seen[-1][0] == "claude_code@bberry" and "🌿 Using Claude Code (bberry) instead." in said

def test_then_to_codex(team, ws):
    agent, made, seen = team
    made["claude_code@g-account"].script = [out]; made["claude_code@bberry"].script = [out]
    agent.run("hi"); assert seen[-1][0] == "codex"

def test_it_comes_back_to_the_first_when_alive(team, ws):
    agent, made, seen = team
    made["claude_code@g-account"].script = [out]; agent.run("hi")
    homestore.clear_cooldown("claude_code:g-account")
    assert "🌿 Claude Code (g-account) is available again." in lines(agent, "again")

def test_a_check_in_switches_with_nobody_to_ask(team, ws, monkeypatch):
    ws.save_config({"brains": {"mode": "ask"}}); sent = []
    monkeypatch.setattr(tools, "send_notification", lambda w, text: sent.append(text))
    agent, made, seen = team
    made["claude_code@g-account"].script = [out]
    agent.run("check", "heartbeat", "heartbeat")
    assert seen[-1][0] == "claude_code@bberry" and any("bberry" in s for s in sent)

def test_everything_out_gives_the_floor_never_legume(team, ws):
    agent, made, seen = team
    for key in ("claude_code:g-account", "claude_code:bberry", "codex:default"):
        homestore.set_cooldown(key, time.time() + 3600, "limit")
    reply = agent.run("hi")
    assert made["legume"].prompts == [] and "back" in reply

def test_no_account_offer_when_a_list_is_set(team, ws):
    agent, made, seen = team; asked = []
    made["claude_code@g-account"].script = [out]
    agent.run("hi", "terminal", "terminal", approver=lambda r: asked.append(r) or ALLOW)
    assert not any(r.choices for r in asked)
```

- [ ] **Step 2: Run** them — Expected: FAIL (bberry is skipped as already tried; ask mode asks).
- [ ] **Step 3: Implement.** `tried`/`attempts` keyed by `session_key` in `router.py:159,366,369,373` and
  `agent.py:367`; `effective_mode` in `choose`/`expected`; `_offer_accounts` returns early when a list is set; in
  `_announce`, name entries with `brains.key_label(spec.session_key, show_default)` where `show_default` is true when
  the chain holds another account of the same kind (both the failure line and the "available again" line).
- [ ] **Step 4: Run** `tests/test_brain_chain.py tests/test_more_brains.py tests/test_brain_survival.py tests/test_legume_mode.py tests/test_heartbeat.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Move down the owner's list in code, and come back when the first is alive"`

### Task 3: The same level after a switch

**Files:**
- Create: `src/mishmish/levels.py`
- Modify: `src/mishmish/brains.py` (`_spec` uses the level), `src/mishmish/router.py:170` (`_choose_model`)
- Modify: `src/mishmish/brain_cli.py` (`set_level`, `chat_command` `/brain level`, `CHAT_USAGE`), `cli.py` (`level` action),
  `workspace.py` (`DEFAULT_CONFIG["brains"]["level"] = None`), `dashboard.py` (`"level": "/api/brains/level"`, route loop),
  `dashboard_actions.brain_action` (`"level"`)
- Test: `tests/test_brain_chain.py`

**Interfaces:**
- Produces, in `levels.py`:
  - `LEVELS = ("everyday", "strong")`
  - `DEFAULTS: dict[str, dict[str, str]]` — the pairs in Global Constraints; codex/openai values are the families `"sol"`
    / `"astra"`.
  - `FALLBACK = {"sol": "gpt-6.2-sol", "astra": "gpt-6.2-astra"}`
  - `def newest(family: str, codex_home: Path | None = None) -> str` — highest version among `models[].slug` matching
    `gpt-<major>[.<minor>]-<family>` with `visibility == "list"` in `<codex_home>/models_cache.json`; versions compare
    as integer tuples (`6.10` > `6.2`); any read/parse problem → `FALLBACK[family]`.
  - `def default_model(kind: str, level: str, account_env: dict | None = None) -> str | None`
- Produces, in `brains.py`: `def level(ws) -> str | None` (`brains.level` if in `LEVELS`). In `_spec`, when a level is
  set: `everyday = models.everyday or default_model(kind, "everyday", env)`, same for strong, and chat uses the level's
  model; unset: today's code.
- Produces, in `brain_cli.py`: `def set_level(ws, value: str) -> str` →
  `"Chat now uses the strong level: Claude Code opus, Codex gpt-6.2-astra."` (one `label model` per kind in the chain);
  `value == "off"` clears it.
- `_choose_model`: with a list and a level set, return `spec` unchanged except on the `heartbeat` channel (everyday, as today).

- [ ] **Step 1: Write the failing tests.** A `codex_models(tmp_path, monkeypatch, slugs)` helper writes
  `{"models": [{"slug": s, "visibility": "list"} for s in slugs]}` to `$CODEX_HOME/models_cache.json`.

```python
def test_strong_means_opus_and_the_newest_astra(team, ws, tmp_path, monkeypatch):
    codex_models(tmp_path, monkeypatch, ["gpt-6.2-astra", "gpt-6.10-astra", "gpt-6.2-sol"])
    brain_cli.set_chain(ws, ["g-account", "codex"]); brain_cli.set_level(ws, "strong")
    assert [s.model for s in brains.resolve_chain(ws)] == ["opus", "gpt-6.10-astra"]

def test_a_switch_keeps_the_level(team, ws):
    agent, made, seen = team
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"]); brain_cli.set_level(ws, "strong")
    made["claude_code@g-account"].script = [out]; made["claude_code@bberry"].script = [out]
    agent.run("hi")
    assert seen[-2:] == [("claude_code@bberry", "opus"), ("codex", "gpt-6.2-astra")]

def test_without_a_level_default_stays_default(team, ws):
    brain_cli.set_chain(ws, ["g-account"])
    assert brains.resolve_chain(ws)[0].model is None

def test_the_owners_models_beat_the_defaults(team, ws):
    brain_cli.set_models(ws, "claude_code", "haiku", None, None)
    brain_cli.set_chain(ws, ["g-account"]); brain_cli.set_level(ws, "everyday")
    assert brains.resolve_chain(ws)[0].model == "haiku"

def test_no_step_down_with_a_list(team, ws, monkeypatch):
    agent, made, seen = team
    brain_cli.set_chain(ws, ["codex"]); brain_cli.set_level(ws, "strong")
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(85, resets_in=36000))
    said = lines(agent, "hi")
    assert seen[-1] == ("codex", "gpt-6.2-astra") and not any("everyday model" in s for s in said)

@pytest.mark.parametrize("content", [None, "not json", "{}", '{"models": 3}'])
def test_a_missing_or_broken_model_list_falls_back(tmp_path, content):
    if content is not None: (tmp_path / "models_cache.json").write_text(content)
    assert levels.newest("astra", tmp_path) == "gpt-6.2-astra"

def test_the_chat_sets_the_level(team, ws):
    brain_cli.set_chain(ws, ["g-account", "codex"])
    assert brain_cli.chat_command(ws, "/brain level strong").startswith("Chat now uses the strong level: Claude Code opus")
```

- [ ] **Step 2: Run** — Expected: FAIL (`levels` missing).
- [ ] **Step 3: Implement** the Interfaces. Codex reads the account's own `CODEX_HOME` (`accounts.env_for`), falling
  back to `usage.codex_home()`.
- [ ] **Step 4: Run** `tests/test_brain_chain.py tests/test_more_brains.py tests/test_dashboard_parity.py` — Expected: PASS
  (except the known failure).
- [ ] **Step 5: Commit** `git commit -m "Keep the model level across a switch: Sonnet with sol, Opus with astra"`

### Task 4: Showing it: status line, `mishmish brain`, `use`

**Files:**
- Modify: `src/mishmish/statusline.py:367` (`piece_brain`), `:456` (`piece_next`)
- Modify: `src/mishmish/brain_cli.py` (`status_lines` Next, `chain_lines` account label, `use`, `use_account`)
- Test: `tests/test_brain_chain.py`, `tests/test_statusline.py` (existing tests must still pass)

**Interfaces:**
- Consumes: `brains.key_label`, `chain_setting`, Task 3 levels.
- Produces: `def shown_name(ws, spec: BrainSpec) -> str` in `brain_cli.py` — `key_label(spec.session_key, True)` when
  `accounts.all_accounts(spec.kind)` has more than one account, else `spec.label`. Used by `piece_brain`, `piece_next`,
  `status_lines`, `chain_lines`.
- `use(ws, name)` and `use_account(ws, kind, account, project_only)`: with a list set, move (or insert) that entry to the
  front of `brains.chain` and say `"… is now first in your list."`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_status_line_names_account_and_model(team, ws):
    brain_cli.set_chain(ws, ["bberry", "codex"]); brain_cli.set_level(ws, "strong")
    spec = brains.resolve_chain(ws)[0]
    assert statusline.piece_brain(ws, spec)[0] == "Claude Code (bberry) · opus"
    assert statusline.piece_next(ws, spec)[0] == "next: Codex"

def test_brain_shows_the_next_accounts(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    assert "Next     Claude Code (bberry), then Codex" in brain_cli.status_lines(ws)

def test_use_moves_an_entry_to_the_front(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    brain_cli.use(ws, "codex")
    assert brains.chain_setting(ws)[0] == "codex"
    brain_cli.use_account(ws, "claude_code", "bberry", False)
    assert brains.chain_setting(ws)[:2] == ["claude_code@bberry", "codex"]
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces.
- [ ] **Step 4: Run** `tests/test_brain_chain.py tests/test_statusline.py tests/test_brain_display.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Show the account and model in the status line and in mishmish brain"`

### Task 5: Changing settings by talking

**Files:**
- Create: `src/mishmish/chat_settings.py`
- Modify: `src/mishmish/tools.py:347` (add `chat_settings.tool_list()`), `ToolBox.__init__` (drop `TOOL_NAMES` when
  `not chat_settings.enabled(workspace)` and the default tool list is used)
- Modify: `src/mishmish/mcp_server.py:19` (`EXPOSED_TOOLS` gets the three tools; not `HELPER_TOOLS`; drop them when off)
- Modify: `src/mishmish/safety.py:36-38` (`show_settings` → `READ_ONLY_TOOLS`; `change_settings`,
  `undo_settings_change` → `OWN_FOLDER_TOOLS`)
- Modify: `src/mishmish/workspace.py` (`DEFAULT_CONFIG["chat"]["change_settings"] = True`; `"settings-changes.jsonl"`
  in `PRIVATE_PATTERNS`)
- Create: `tests/test_chat_settings.py`

**Interfaces:**
- Consumes: `brain_cli.set_chain`, `clear_chain`, `set_level`, `set_mode`, `set_models`, `use_account`, `everywhere`;
  `statusline.set_items`, `statusline.save`.
- Produces, in `chat_settings.py`:
  - `TOOL_NAMES = ("change_settings", "show_settings", "undo_settings_change")`, `CHANGES_FILE = "settings-changes.jsonl"`
  - `ALLOWED: dict[str, Callable[[Any], Any]]` — key → validator returning the cleaned value or raising `ValueError`.
    Exactly: `brains.chain` (list or `"off"`), `brains.level` (`everyday|strong|off`), `brains.account.<kind>` (account
    name), `brains.models.<kind>.everyday|strong|chat`, `brains.mode`, `brains.warn_percent`, `brains.switch_percent`,
    `brains.last_words_percent`, `brains.free_checkins`, `brains.legume.enabled`, `max_steps`, `heartbeat.enabled`,
    `heartbeat.every_minutes`, `heartbeat.active_hours`, `heartbeat.notify`, `heartbeat.fresh_session`,
    `experience.auto_recall`, `experience.recall_limit`, `experience.min_score`, `learning.mode`, `learning.every_turns`,
    `statusline.enabled`, `statusline.items`, `chat.show_commands`, `chat.change_settings` (only `false`),
    `shell.timeout`, `anthropic.thinking`, `anthropic.effort`, `anthropic.server_fallbacks`, `anthropic.compaction`,
    `openai.reasoning_effort`, `openai.max_history_chars`, `telegram.status_messages`, `telegram.show_tool_calls`,
    `discord.status_messages`, `discord.show_tool_calls`. Generic keys check the type of the current value.
  - `def enabled(ws) -> bool`
  - `def change(ws, setting: str, value: Any, everywhere: bool = False) -> str` — refuses on channel `heartbeat`
    (`tools.RUNTIME.channel`), when off, and for keys not in `ALLOWED` with
    `"I can't change {setting} from a chat: it decides what runs, where your data goes, who can talk to me or what is
    allowed. Change it with mishmish config {setting} VALUE or on the dashboard."`; brain settings go through the
    `brain_cli` setters; appends `{"id", "time", "session", "setting", "before", "after"}` to `CHANGES_FILE`; returns
    `"✓ {setting}: {before} → {after}. Say undo to put it back."`
  - `def undo(ws, change_id: str | None = None) -> str` — puts `before` back for the last (or given) change and logs it.
  - `def recent(ws, limit: int = 10) -> list[dict]`
  - `def show(ws) -> str` — the chain, level, mode, models per level, and the option, in plain lines.
  - `def tool_list() -> list[Tool]` — `change_settings(changes: [{setting, value}], everywhere?: bool)`,
    `show_settings()`, `undo_settings_change(id?: str)`; descriptions say changes apply right away and list the
    allowed settings.

- [ ] **Step 1: Write the failing tests** in `tests/test_chat_settings.py` (reuse `team` via
  `from test_brain_chain import team  # noqa: F401`; `run = lambda name, args: ToolBox(ws).run(name, args)`;
  set `tools.RUNTIME.channel = "telegram"`).

```python
def test_the_list_and_level_change_at_once(team, ws):
    out = run("change_settings", {"changes": [{"setting": "brains.chain", "value": ["g-account", "bberry", "codex"]},
                                              {"setting": "brains.level", "value": "strong"}]}).content
    assert "Say undo" in out and brains.chain_setting(ws)[0] == "claude_code@g-account" and brains.level(ws) == "strong"

def test_undo_puts_it_back(team, ws):
    run("change_settings", {"changes": [{"setting": "brains.mode", "value": "off"}]})
    run("undo_settings_change", {})
    assert brains.mode(ws) == "ask"

@pytest.mark.parametrize("setting", ["brains.claude_command", "codex.command", "openai.base_url", "safety.mode",
                                     "telegram.allowed_user_ids", "experience.hive", "statusline.custom"])
def test_what_hands_over_the_computer_is_refused(team, ws, setting):
    out = run("change_settings", {"changes": [{"setting": setting, "value": "x"}]}).content
    assert "can't change" in out and f"mishmish config {setting}" in out

@pytest.mark.parametrize("setting,value", [("brains.switch_percent", "lots"), ("heartbeat.enabled", "yes")])
def test_a_wrong_type_is_refused(team, ws, setting, value):
    before = json.dumps(ws.config)
    assert "expects" in run("change_settings", {"changes": [{"setting": setting, "value": value}]}).content
    assert json.dumps(ws.config) == before

def test_not_during_a_check_in(team, ws):
    tools.RUNTIME.channel = "heartbeat"
    assert "check-in" in run("change_settings", {"changes": [{"setting": "brains.mode", "value": "auto"}]}).content

def test_when_off_the_tools_are_not_offered(team, ws):
    run("change_settings", {"changes": [{"setting": "chat.change_settings", "value": False}]})
    assert not set(chat_settings.TOOL_NAMES) & set(ToolBox(ws).tools)

def test_it_works_through_the_mcp_server(team, ws):
    names = [t.name for t in MCPServer(ws, "telegram").toolbox.specs]
    assert "change_settings" in names
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces.
- [ ] **Step 4: Run** `tests/test_chat_settings.py tests/test_tools.py tests/test_safety.py tests/test_providers.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Let the owner change mishmish's settings by talking to it"`

### Task 6: Chat changes survive the protected-settings guard

**Files:**
- Modify: `src/mishmish/agent.py:269-285` (`_run_backend_turn`)
- Modify: `src/mishmish/chat_settings.py` (`bless_recorded`)
- Test: `tests/test_chat_settings.py`

**Interfaces:**
- Produces: `def bless_recorded(ws, session: str, since: float) -> None` — for each `CHANGES_FILE` entry with this
  `session` and `time >= since` whose `setting` is in `ALLOWED`, read that key's current value from
  `config.local.json` and pass `{section: {...}}` to `ws._accept_owner_change`. Keys outside `ALLOWED` are never
  blessed, so a forged line can't keep a `safety` or `codex.command` edit.
- `_run_backend_turn` notes `started = time.time()` before `run_turn` and calls `bless_recorded` before
  `restore_protected_settings`.

- [ ] **Step 1: Write the failing tests.** `ActingBackend(FakeBackend)` overrides `run_turn` to call `self.act()` before
  returning `"ok"`, standing in for the MCP process: it works on a second `Workspace(ws.root)` object, as that process
  would. `raw_edit(ws, section, key, value)` rewrites `config.local.json` by hand. The agent's router factory returns
  the `ActingBackend` for every spec; `ws.save_config({"safety": {"mode": "careful"}})` first.

```python
def test_a_chat_change_survives_the_guard_and_a_raw_edit_does_not(ws, acting):
    agent, backend = acting
    def act():
        other = Workspace(ws.root); tools.RUNTIME.session = "telegram-1"
        chat_settings.change(other, "brains.mode", "auto")
        raw_edit(ws, "safety", "mode", "free")
    backend.act = act
    agent.run("set it up", "telegram-1", "telegram")
    ws.reload()
    assert brains.mode(ws) == "auto" and ws.config["safety"]["mode"] == "careful"

def test_a_forged_record_cannot_bless_a_protected_key(ws, acting):
    agent, backend = acting
    def act():
        with open(ws.root / chat_settings.CHANGES_FILE, "a") as f:
            f.write(json.dumps({"id": "x", "time": time.time(), "session": "telegram-1", "setting": "safety.mode",
                                "before": "careful", "after": "free"}) + "\n")
        raw_edit(ws, "safety", "mode", "free")
    backend.act = act
    agent.run("go", "telegram-1", "telegram")
    ws.reload()
    assert ws.config["safety"]["mode"] == "careful"
```

- [ ] **Step 2: Run** — Expected: FAIL (the mode change is undone).
- [ ] **Step 3: Implement** the Interfaces.
- [ ] **Step 4: Run** `tests/test_chat_settings.py tests/test_safety.py tests/test_account_safety.py tests/test_workspace.py` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Keep changes the owner asked for in a chat when the turn's guard runs"`

### Task 7: The dashboard card

**Files:**
- Modify: `src/mishmish/dashboard_actions.py` (`brains_view`, `brain_action`: `"chain"`, `"level"`, `"settings-undo"`)
- Modify: `src/mishmish/dashboard.py` (route loop gets `"settings-undo"`)
- Modify: `src/mishmish/assets/dashboard.html` (`loadBrains`)
- Test: `tests/test_dashboard_truth.py`, `tests/test_dashboard_parity.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces, in `brains_view`: `"chain_list": brains.chain_setting(ws)`, `"level": brains.level(ws)`,
  `"levels": list(levels.LEVELS)`, `"change_settings": chat_settings.enabled(ws)`, `"changes": chat_settings.recent(ws)`,
  `"entries"`: every entry that could go in a list (`kind`, `kind@account` for each account, `legume`, `worker`, API
  kinds with a cap), each `{"entry", "label"}` with `label` from `brains.key_label`.
- Page: a card **"Your list"** above "The chain": the entries in order with ↑ ↓ and Remove, a select of `entries` with
  Add, "Use only this list" (`/api/brains/chain {entries}`) and "Back to automatic" (`/api/brains/chain {off: true}`);
  a segmented **Level** control (everyday / strong / not set) → `/api/brains/level`; a switch **"Let the chat change
  my settings"** → `/api/config {key: "chat.change_settings", value}`; **"Changed from the chat"**: `changes` with an
  Undo button each → `/api/brains/settings-undo {id}`. Account names on "The chain" use the same `(account)` form.

- [ ] **Step 1: Write the failing tests** in `tests/test_dashboard_truth.py`:

```python
def test_the_page_shows_the_list_level_and_changes_that_are_on_disk(app, ws, ...):
    brain_cli.set_chain(ws, ["codex"]); brain_cli.set_level(ws, "strong")
    chat_settings.change(ws, "brains.mode", "off")
    view = app.route("GET", "/api/brains", {}, {})
    assert view["chain_list"] == ["codex"] and view["level"] == "strong"
    assert view["changes"][0]["setting"] == "brains.mode" and view["change_settings"] is True

def test_undo_on_the_page_is_the_same_undo(app, ws):
    chat_settings.change(ws, "brains.mode", "off")
    post(app, "/api/brains/settings-undo", id=chat_settings.recent(ws)[0]["id"])
    assert brains.mode(ws) == "ask"
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces, then open the dashboard against a real workspace read-only copy
  (`cp -r ~/Developer/ihyaa/.mishmish "$SCRATCH/ihyaa"`, `MISHMISH_HOME=$SCRATCH/ihyaa mishmish dashboard`) and check the
  card shows that project's real chain and accounts.
- [ ] **Step 4: Run** `tests/test_dashboard_truth.py tests/test_dashboard_parity.py tests/test_dashboard.py` — Expected: PASS
  (except the known failure).
- [ ] **Step 5: Commit** `git commit -m "Choose the list, the level and the chat option on the dashboard"`

### Task 8: Words: README, help, What's new

**Files:**
- Modify: `README.md:426-436` (the accounts paragraph: the owner's list may hop accounts; the vendor-terms risk is theirs),
  the brains section (`brain chain`, `brain level`, setting things up by talking, `chat.change_settings`)
- Modify: `src/mishmish/help.py:148` area (brain help lines for `chain` and `level`; a line on talking to change settings)
- Modify: `src/mishmish/assets/CHANGELOG.md` — new top entry `## 2026-12-09 · Your own list of brains` with three
  bullets: the list with accounts (and the terms risk), the same level after a switch with the status line, setting it
  up by talking (terminal or Telegram) with undo and the option to turn it off.
- Test: `tests/test_whatsnew.py`, full suite

- [ ] **Step 1: Write** the words above, plain language, garden voice where mishmish speaks.
- [ ] **Step 2: Run** the full suite `.venv/bin/python -m pytest -q -p no:cacheprovider` — Expected: everything passes except
  the known failure.
- [ ] **Step 3: Check the real workspaces read-only:** `mishmish brain` and `mishmish brain list` in `~/Developer/ihyaa`
  and `~/Developer/DataFlowers` print as before (no list set there), nothing written (`git status` in each is unchanged).
- [ ] **Step 4: Commit** `git commit -m "Explain the brain list, levels and changing settings by talking"`
