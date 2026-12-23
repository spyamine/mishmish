"""`mishmish brain`, `/brain` in chat, and the brain lines of `mishmish status`."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import replace
from typing import Callable

from . import accounts, auth, brain_record, brains, homestore, legume, policy, presets, usage
from .brains import BrainSpec, resolve_chain
from .safety import printable
from .workspace import Workspace


def usage_text(spec: BrainSpec, now: float | None = None, ws: Workspace | None = None) -> str:
    """Show saved remaining quota and when it was checked, without making provider calls."""
    now = time.time() if now is None else now
    if spec.cap_usd is not None:
        return f"${homestore.spend(spec.key, now):.2f} of ${spec.cap_usd:g} this month (estimated)"
    if spec.is_local:
        return "local, no limit"
    reading = homestore.usage(spec.key)
    if ws is not None and spec.kind == "codex":
        env = accounts.env_for(spec.kind, spec.account)
        reading = usage.codex_account_reading(spec.account, usage.codex_home(env or None))
    parts = usage.quota_parts(reading, now)
    if not parts:
        return "usage unknown"
    age = now - float(reading.get("checked_at") or now)
    return " · ".join(parts) + f" · checked {usage.in_words(max(age, 60))} ago"


def model_text(ws: Workspace, spec: BrainSpec) -> str:
    if spec.role == "legume":
        return legume.legume_model(ws, spec) or "not set up"
    return spec.model or _codex_config_model(spec) or "default model"


def _codex_config_model(spec: BrainSpec) -> str | None:
    """With no model of ours, Codex uses the one in its own config file, so that's the one to name."""
    if spec.kind != "codex":
        return None
    try:
        text = (usage.codex_home(accounts.env_for(spec.kind, spec.account) or None) / "config.toml").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        if line.lstrip().startswith("["):  # top-level settings come first: a `model` below here belongs to something else
            return None
        match = re.match(r"""\s*model\s*=\s*["']([^"']+)["']""", line)
        if match:
            return match[1]
    return None


def shown_name(ws: Workspace, spec: BrainSpec) -> str:
    """"Claude Code (bberry)" when that kind has more than one account set up, else just "Claude Code"."""
    if spec.kind in accounts.ENV_VAR and len(accounts.all_accounts(spec.kind)) > 1:
        return brains.key_label(spec.session_key, show_default=True)
    return spec.label


def active_brain(ws: Workspace) -> BrainSpec | None:
    """The brain to show as in use. The `provider` setting can't tell you: it's only where the main brain starts out."""
    from .router import Router

    return Router(ws).expected()


def brain_text(ws: Workspace) -> str:
    active = active_brain(ws)
    return f"{active.label} · {model_text(ws, active)}" if active else "none (all blocked)"


def status_lines(ws: Workspace) -> list[str]:
    chain = resolve_chain(ws)
    active = active_brain(ws)
    if active is None:
        return [presets.nobody(ws) if presets.private(ws) else f"{'Brain':<9}none (all blocked)"]
    now = time.time()
    state = brains.health(ws, active, now)
    following = [s for s in chain if s != active]
    next_text = ", then ".join(f"{s.label} ({model_text(ws, s)})" if s.is_local else shown_name(ws, s) for s in following)
    switch = "auto (your list)" if brains.chain_setting(ws) else brains.mode(ws)
    return [
        f"{'Brain':<9}{shown_name(ws, active)} · {model_text(ws, active)}",
        f"{'Usage':<9}{usage_text(active, now, ws)}",
        f"{'Next':<9}{next_text or '-'}",
        f"{'Health':<9}{'OK' if state.ok else brains.describe_health(active, state, now)}",
        f"{'Switch':<9}{switch}",
        *([f"{'Preset':<9}{presets.chosen(ws)}"] if presets.chosen(ws) else []),
        *([f"{'Level':<9}{brains.level(ws)}"] if brains.level(ws) else []),
        f"{'Settings':<9}{SCOPE_WORDS[scope(ws)]}",
    ]


# ----------------------------------------------------------------------------- every project, or just this one
PROJECT_ONLY = ("accounts", "blocked", "enabled", "project_order")


def everywhere(ws: Workspace) -> str:
    """This project's brain settings become this computer's, for every project, and this project follows them."""
    from .workspace import _deep_merge

    if policy.from_a_turn():
        raise ValueError("Only you choose this, never a brain: it holds for every project.")
    own, before = ws.own_local_section("brains"), homestore.computer_brains()
    shared = {k: v for k, v in _deep_merge(before, own).items() if k not in PROJECT_ONLY}
    stays = before.get("preset") == presets.PRIVATE and shared.get("preset") != presets.PRIVATE
    if stays:  # turning that off everywhere takes more than copying another project's settings
        shared["preset"] = presets.PRIVATE
    shared.setdefault("order", [brains.main_kind(ws)])  # so the main brain comes along, not only the backups
    homestore.set_computer_brains(shared)
    ws.replace_local_section("brains", {k: own[k] for k in (*PROJECT_ONLY, *(("preset",) if stays else ())) if k in own})
    return ("These brain settings now apply to every project on this computer. "
            + ("Private stays on in the others: turn it off there with `mishmish brain preset off`. " if stays else "")
            + "A change you make in one project stays in that project.")


def scope(ws: Workspace) -> str:
    """"project": only this project's. "computer": this computer's. "changed": the computer's, with changes made here."""
    if not homestore.computer_brains():
        return "project"
    return "changed" if any(k not in PROJECT_ONLY for k in ws.own_local_section("brains")) else "computer"


SCOPE_WORDS = {"project": "this project only (/brain everywhere uses them in every project)",
               "computer": "this computer's, in every project",
               "changed": "this computer's, changed in this project (/brain everywhere makes these the computer's)"}


def chain_lines(ws: Workspace) -> list[str]:
    now = time.time()
    lines = []
    active = active_brain(ws)
    for i, spec in enumerate(resolve_chain(ws), 1):
        state = brains.health(ws, spec, now)
        word = "active" if spec == active and state.ok else brains.describe_health(spec, state, now)
        detail = legume.legume_model(ws, spec) if spec.role == "legume" else usage_text(spec, now, ws)
        lines.append(f"  {i}  {shown_name(ws, spec):<26}{word:<26}{detail or 'not set up'}")
    pending = brains.pending_consent(ws)
    if pending:
        names = ", ".join(brains.LABELS[p] for p in pending)
        lines.append(f"  Not used yet: {names}. Run `mishmish brain` in a terminal to answer.")
    return lines


# ----------------------------------------------------------------------------- free checks
def login_ok(ws: Workspace, spec: BrainSpec) -> bool | None:
    """Is this brain signed in? Uses the vendors' free status commands. None = doesn't apply or can't tell."""
    account_env = accounts.env_for(spec.kind, spec.account)
    try:
        if spec.kind == "codex":
            exe = brains.program_path(ws, "codex")
            return subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=30, env={**os.environ, **account_env},
                                  stdin=subprocess.DEVNULL).returncode == 0 if exe else None
        if spec.kind == "claude_code":
            exe = brains.program_path(ws, "claude_code")
            if not exe:
                return None
            out = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30, env=auth.claude_env(account_env),
                                 stdin=subprocess.DEVNULL).stdout
            return bool(json.loads(out).get("loggedIn"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if spec.kind == "anthropic":
        return bool(ws.credential("anthropic_api_key")) or ws.config["anthropic"].get("auth") == "oauth"
    if spec.kind == "openai":
        return bool(ws.credential("openai_api_key") or ws.config["openai"].get("base_url"))
    return None


def doctor_lines(ws: Workspace) -> list[str]:
    now, lines = time.time(), []
    for spec in resolve_chain(ws):
        state = brains.health(ws, spec, now)
        signed = login_ok(ws, spec)
        login = "" if signed is None else (", signed in" if signed else ", NOT signed in")
        try:
            brains.build_provider(ws, _with_model(ws, spec))
            problem = ""
        except Exception as e:
            problem = f": {e}".split("\n")[0]
        mark = "✓" if state.ok and signed is not False and not problem else "✗"
        lines.append(f"  {mark} {spec.label}: {brains.describe_health(spec, state, now)}{login}{problem}")
    return lines


def _with_model(ws: Workspace, spec: BrainSpec) -> BrainSpec:
    return replace(spec, model=legume.legume_model(ws, spec)) if spec.role == "legume" else spec


DRILL_PROMPT = "Fire drill. Reply with exactly: pong"


def drill(ws: Workspace, say: Callable[[str], None] = print,
          factory: Callable[[Workspace, BrainSpec], object] | None = None) -> bool:
    """Pretend the main brain died and check each backup really answers. Each sends one very small real message."""
    factory = factory or brains.build_provider
    healthy = True
    for spec in resolve_chain(ws)[1:]:
        state = brains.health(ws, spec)
        if not state.ok:
            say(f"  ✗ {spec.label}: {brains.describe_health(spec, state)}")
            healthy = False
            continue
        try:
            provider = factory(ws, _with_model(ws, spec))
            if hasattr(provider, "run_turn"):
                reply = provider.run_turn(DRILL_PROMPT, {}, "drill", lambda kind, data: None)
            else:
                messages: list[dict] = []
                provider.add_user_message(messages, DRILL_PROMPT)
                reply = provider.step("You are being tested.", messages, []).text
            ok = bool((reply or "").strip())
            say(f"  {'✓' if ok else '✗'} {spec.label}: {'answered' if ok else 'gave no answer'}")
            healthy = healthy and ok
        except Exception as e:
            say(f"  ✗ {spec.label}: {str(e)[:200]}")
            healthy = False
    return healthy


# ----------------------------------------------------------------------------- changing the chain
def set_mode(ws: Workspace, value: str) -> str:
    if value not in brains.MODES:
        raise ValueError(f"Choose one of: {', '.join(brains.MODES)}.")
    ws.save_config({"brains": {"mode": value}})
    explain = {"auto": "I switch brains by myself and tell you.",
               "ask": "I propose a switch first. Without an answer, nothing goes to another vendor.",
               "off": "I only warn. When a brain is out, you get a plain status reply."}
    return f"Switch mode: {value}. {explain[value]}"


def set_preset(ws: Workspace, value: str) -> str:
    """How brains are chosen, in one word. Yours alone: it decides where what you say may go."""
    if policy.from_a_turn():
        raise ValueError("Only you choose this, never a brain: it decides where what you say may go.")
    value = value.strip().lower()
    if value != "off" and value not in presets.PRESETS:
        raise ValueError(f"Choose one of: {', '.join(presets.PRESETS)}, off.")
    was_private = presets.private(ws)
    ws.save_config({"brains": {"preset": value}})  # "off" is written down too: it also holds when this computer has another one
    if value == presets.PRIVATE:
        text = f"🔒 Private is on. {presets.WORDS[value]} What is running already goes on: /stop ends it.\n{presets.STAYS}"
        return text if resolve_chain(ws) else f"{text}\n{presets.nobody(ws)}"
    left = (" What was said while Private was on stays on this computer: the next brain is told that something was said, not what."
            if was_private else "")
    if value == "off":
        return "No preset: brains are chosen as before." + left
    kept = " You gave an order yourself, so that stays." if value in (presets.BEST, presets.ECONOMY) and presets.placed_by_you(ws) else ""
    return f"Preset: {value}. {presets.WORDS[value]}{kept}{left}"


def preset_text(ws: Workspace) -> str:
    lines = [f"Preset: {presets.chosen(ws) or 'none, brains are chosen as before'}.", ""]
    lines += [f"  {name:<9}{words}" for name, words in presets.WORDS.items()]
    return "\n".join([*lines, "", "Choose: mishmish brain preset auto|best|economy|private|off · why this order: mishmish brain why"])


def set_results(ws: Workspace, value: str) -> str:
    if policy.from_a_turn():
        raise ValueError("Only you choose this, never a brain: it is about its own work.")
    if value.strip().lower() not in ("on", "off"):
        raise ValueError("Say on or off.")
    ws.save_config({"brains": {"use_results": value.strip().lower() == "on"}})
    return f"{'How each brain did here may now change the order.' if brain_record.in_use(ws) else 'How each brain did no longer changes the order.'} {brain_record.explain(ws)}"


def set_price(ws: Workspace, kind: str = "", given: str = "", out: str = "") -> str:
    """What a paid brain costs, in dollars for a million tokens in and out. Economy ranks by it, and nothing else uses it."""
    if policy.from_a_turn():
        raise ValueError("Only you say what a brain costs, never a brain.")
    if kind not in brains.API_KINDS:
        raise ValueError(f"Only paid brains have a price: {', '.join(brains.API_KINDS)}.")
    if given.lower() == "off":
        ws.save_config({"brains": {"items": {kind: {"price": None}}}})
        return f"{brains.LABELS[kind]} has no price any more, so with Economy it comes after those that have one."
    try:
        dollars = [float(given), float(out)]
    except ValueError:
        dollars = []
    if not dollars or not all(0 <= d < math.inf for d in dollars):
        raise ValueError(f"Say what a million tokens cost, in and out, in dollars: mishmish brain price {kind} 1.25 10")
    ws.save_config({"brains": {"items": {kind: {"price": {"input": dollars[0], "output": dollars[1]}}}}})
    return f"{brains.LABELS[kind]}: ${dollars[0]:g} in and ${dollars[1]:g} out for a million tokens. Economy ranks paid brains by this."


def price_text(ws: Workspace) -> str:
    lines = []
    for kind in brains.API_KINDS:
        known = presets.price(ws, kind) is not None and brains.settings(ws)["items"][kind]["price"]
        lines.append(f"  {brains.LABELS[kind]:<12}" + (f"${known['input']:g} in, ${known['output']:g} out" if known else "not known"))
    return "\n".join(["What a million tokens cost, as you gave it. Economy ranks paid brains by this.", *lines,
                      "Change it: mishmish brain price NAME IN OUT, or NAME off"])


def why_text(ws: Workspace) -> str:
    """Which brain the next message goes to, and why each one is where it is. Nothing is asked of any of them."""
    active, rows = active_brain(ws), presets.explain(ws)
    width = max((len(row["label"]) for row in rows), default=0)
    lines = [f"Preset: {presets.chosen(ws) or 'none'} · switching: {brains.effective_mode(ws)} · next message: "
             + (shown_name(ws, active) if active else "no brain"), ""]
    for row in rows:
        state = "" if not row["place"] or row["ok"] else f" · now: {row['state']}"
        lines.append(f"  {row['place'] or '–'}  {row['label']:<{width}}  {row['why']}{state}")
    return "\n".join(lines)


def _to_front(ws: Workspace, entry: str) -> None:
    wanted = brains.chain_setting(ws) or []
    ws.save_config({"brains": {"chain": [entry] + [e for e in wanted if e != entry]}})


def use(ws: Workspace, name: str) -> str:
    """A preference, not a lock. With the owner's list, it moves that entry to the front instead."""
    if "@" in name:
        return set_project_brain(ws, name, True, first=True)
    if brains.chain_setting(ws):
        entry = _resolve_entry(name)
        _to_front(ws, entry)
        return f"{brains.key_label(entry)} is now first in your list."
    known = {s.name for s in resolve_chain(ws)} | set(brains.PROGRAMS) | set(brains.API_KINDS)
    if name not in known:  # not a brain: an account name like "personal" works too, as it does with a list
        return set_project_brain(ws, _resolve_entry(name), True, first=True)
    if name in brains.PROGRAMS:
        homestore.set_consent(name, True)  # naming it yourself is the consent
    label = brains.LABELS.get(name, name)
    before = brains.settings(ws).get("prefer")
    ws.save_config({"brains": {"prefer": name}})
    chain = resolve_chain(ws)
    if not chain or chain[0].name != name:  # blocked, not installed, a paid brain with no cap, or legume mode (always last)
        ws.save_config({"brains": {"prefer": before}})
        chain = resolve_chain(ws)
        stays = f"{chain[0].label} stays first" if chain else "nothing else can answer either"
        return f"{label} can't come first right now, so {stays}. See `mishmish brain`."
    return f"Preferring {label}. If it fails, failover still happens, and I come back when it recovers."


def _list_setting(ws: Workspace, key: str) -> list[str]:
    value = brains.settings(ws).get(key)
    return [str(v) for v in value] if isinstance(value, list) else []


def block(ws: Workspace, name: str, blocked: bool = True) -> str:
    with ws._lock:
        ws.reload()
        current = [b for b in _list_setting(ws, "blocked") if b != name] + ([name] if blocked else [])
        updates = {"blocked": current}
        if blocked and name in brains.PROGRAMS:
            updates["enabled"] = [e for e in brains.enabled_entries(ws) if brains.parse_entry(e)[0] != name]
        ws.save_config({"brains": updates})
    return f"{name} is {'blocked' if blocked else 'allowed again'} in this project."


def set_project_brain(ws: Workspace, name: str, enabled: bool, *, first: bool = False) -> str:
    """Change a concrete account or brain here, leaving computer-wide consent alone."""
    kind, account = brains.parse_entry(_resolve_entry(name))
    if kind in brains.PROGRAMS:
        account = account or accounts.current(ws, kind)
    candidates = brains.project_inventory(ws)
    spec = next((s for s in candidates if s.name == kind and (account is None or s.account == account)), None)
    if spec is None:
        raise ValueError(f"{brains.key_label(name)} needs setup before it can be used here.")
    entry = spec.project_entry
    label = brains.key_label(entry)
    if first and spec.role == "legume":
        raise ValueError("Legume mode stays last in the chain.")
    if not enabled:
        block(ws, entry)
        return f"Disabled {label} in this project."
    if spec.kind in brains.PROGRAMS:
        if not brains.program_path(ws, kind):
            raise ValueError(f"Install {spec.label} before enabling it here.")
        if login_ok(ws, spec) is False:
            raise ValueError(f"Sign in first: {accounts.login_command(kind, spec.account)}")
    if spec.kind in brains.API_KINDS and not (
        ws.credential(f"{kind}_api_key") or (kind == "openai" and ws.config["openai"].get("base_url"))
        or (kind == "anthropic" and ws.config["anthropic"].get("auth") == "oauth")
    ):
        raise ValueError(f"Configure credentials for {label} before enabling it here.")
    with ws._lock:
        ws.reload()
        wanted = brains.chain_setting(ws)
        if spec.kind in brains.API_KINDS and spec.cap_usd is None and (wanted or brains.main_kind(ws) != kind):
            raise ValueError(f"Set a monthly cap for {label} before adding it as a backup.")
        updates = {"blocked": [e for e in _list_setting(ws, "blocked") if e != entry],
                   "enabled": list(dict.fromkeys([*brains.enabled_entries(ws), entry]))}
        if wanted:
            bare_matches = kind in brains.PROGRAMS and account == accounts.current(ws, kind)
            if first:
                updates["chain"] = [entry, *(e for e in wanted if e != entry and not (bare_matches and e == kind))]
            elif entry not in wanted and not (bare_matches and kind in wanted):
                updates["chain"] = [*wanted, entry]
        elif first:
            updates["prefer"] = entry
        ws.save_config({"brains": updates})
    return f"Using {label} first in this project." if first else f"Enabled {label} in this project."


def set_order(ws: Workspace, names: list[str], *, project: bool = False) -> str:
    if project or any("@" in name for name in names):
        ws.save_config({"brains": {"project_order": names}})
    else:
        ws.save_config({"brains": {"order": names, "project_order": None}})
    return "Chain order saved:\n" + "\n".join(chain_lines(ws))


# ----------------------------------------------------------------------------- the owner's own list
VENDOR_NOTE = ("Moving between accounts of one vendor is your call: their terms are written for one person's ordinary use, "
               "so an account could be suspended. mishmish won't mention this again.")


def _resolve_entry(entry: str) -> str:
    """What the owner typed, as stored: "bberry" -> "claude_code@bberry". A bare "codex" means its account in use."""
    entry = entry.strip()
    name, _, account = entry.partition("@")
    kind = name.lower()
    if kind in ("legume", "worker") or (kind in brains.KINDS and kind != "ollama"):
        if not account:
            return kind
        if kind not in accounts.ENV_VAR:
            raise ValueError(f"Only Codex and Claude Code have accounts, so {entry} can't go in the list.")
        if account not in accounts.all_accounts(kind):
            raise ValueError(f"No {kind} account called {account}. Add it: mishmish brain add {kind} --account {account}")
        return f"{kind}@{account}"  # explicit, even for default: a bare kind means "its account in use"
    if account:
        raise ValueError(f"I don't know a brain called {name}. Use claude_code, codex, anthropic, openai, worker or legume.")
    kinds = sorted(k for k in accounts.ENV_VAR if entry in accounts.all_accounts(k))
    if len(kinds) > 1:
        raise ValueError(f"Several brains have an account called {entry}. Say {' or '.join(f'{k}@{entry}' for k in kinds)}.")
    if not kinds:
        raise ValueError(f"I don't know a brain or an account called {entry}. See: mishmish brain list")
    return f"{kinds[0]}@{entry}"


def why_unusable(ws: Workspace, kind: str, account: str | None, earlier_emails: dict[str, str]) -> str | None:
    """Why this entry can't help, or None. `earlier_emails` maps the emails of accounts already in the list to their name."""
    if kind in brains.PROGRAMS:
        if not brains.program_path(ws, kind):
            return "isn't installed"
        account = account or accounts.DEFAULT
        if login_ok(ws, BrainSpec(kind, kind, "backup", account)) is False:
            return f"isn't signed in ({accounts.login_command(kind, account)})"
        who = identity(ws, kind, account)
        email = (who.get("email") or "").lower()
        if email and email in earlier_emails:
            return f"has the same email as {earlier_emails[email]}, so it shares its limits"
        return None
    cfg = brains.settings(ws)
    if kind in brains.API_KINDS and brains._cap((cfg.get("items") or {}).get(kind)) is None:
        return f"has no monthly cap (mishmish brain add {kind} --cap 20)"
    if kind == "worker" and not ((cfg.get("worker") or {}).get("model") if isinstance(cfg.get("worker"), dict) else None):
        return "isn't set up (mishmish brain add worker)"
    return None


def set_chain(ws: Workspace, entries: list[str]) -> str:
    """Use only these brains, in this order. Accounts that can't help are left out, each named once."""
    resolved: list[str] = []
    for entry in entries:
        found = _resolve_entry(entry)
        if found not in resolved:
            resolved.append(found)
    kept, notes, earlier = [], [], {}
    for entry in resolved:
        kind, account = brains.parse_entry(entry)
        if kind in accounts.ENV_VAR:
            account = account or accounts.current(ws, kind)
        why = why_unusable(ws, kind, account, earlier)
        if why:
            notes.append(f"Left out: {account if kind in accounts.ENV_VAR else brains.LABELS.get(kind, kind)} {why}.")
            continue
        if kind in accounts.ENV_VAR:
            email = (identity(ws, kind, account).get("email") or "").lower()
            if email:
                earlier.setdefault(email, account)
        kept.append(entry)
    if not kept:
        raise ValueError("Nothing in that list can answer. " + " ".join(notes))
    ws.save_config({"brains": {"chain": None}})  # replace, not merge
    ws.save_config({"brains": {"chain": kept}})
    for entry in kept:
        kind = brains.parse_entry(entry)[0]
        if kind in brains.PROGRAMS:
            homestore.set_consent(kind, True)  # naming it yourself is the consent
    lines = notes + ["Your list is saved. I use these in order, switch by myself when one runs out, and tell you:"]
    lines += chain_lines(ws)
    kinds = [brains.parse_entry(e)[0] for e in kept if brains.parse_entry(e)[0] in accounts.ENV_VAR]
    if len(kinds) != len(set(kinds)) and homestore.once("notice", "account_hopping"):
        lines.append(VENDOR_NOTE)
    return "\n".join(lines)


def clear_chain(ws: Workspace) -> str:
    ws.save_config({"brains": {"chain": None}})
    return "\n".join(["No list any more: back to the automatic chain."] + chain_lines(ws))


def chain_text(ws: Workspace) -> str:
    wanted = brains.chain_setting(ws)
    if not wanted:
        head = "No list: I use the automatic chain. Choose one with /brain chain A B C (e.g. g-account bberry codex)."
    else:
        head = "Your list: " + ", ".join(brains.key_label(e) for e in wanted) + "."
    return "\n".join([head] + chain_lines(ws))


def set_level(ws: Workspace, value: str) -> str:
    """The level chat runs at on every brain. "off" goes back to each brain's own chat setting."""
    from . import levels

    value = value.strip().lower()
    if value == "off":
        ws.save_config({"brains": {"level": None}})
        return "No level: each brain uses its own chat model again."
    if value not in levels.LEVELS:
        raise ValueError("Choose everyday, strong or off.")
    ws.save_config({"brains": {"level": value}})
    shown, parts = set(), []
    for spec in resolve_chain(ws):
        if spec.is_local or spec.kind in shown:
            continue
        shown.add(spec.kind)
        parts.append(f"{brains.LABELS.get(spec.kind, spec.kind)} {spec.model or 'default model'}")
    extra = " Delegated coding still uses the strong models." if value == "everyday" and presets.chosen(ws) != presets.ECONOMY else ""
    return f"Chat now uses the {value} level: {', '.join(parts) or 'no brain yet'}.{extra}"


def add_api(ws: Workspace, kind: str, cap: float, model: str | None = None) -> str:
    if cap <= 0:
        raise ValueError("A paid brain needs a monthly cap above zero.")
    ws.save_config({"brains": {"items": {kind: {"cap_usd": cap}}}})
    if model:
        ws.save_config({"brains": {"models": {kind: {"everyday": model}}}})
    return (f"Added {brains.LABELS[kind]} with a ${cap:g} monthly cap. mishmish estimates spend, and estimates can drift "
            "from the real bill, so please set a limit in the vendor's console too.")


def remove(ws: Workspace, name: str) -> str:
    cfg = brains.settings(ws)
    items = {k: v for k, v in (cfg.get("items") or {}).items() if k != name}
    ws.save_config({"brains": {"items": None}})
    ws.save_config({"brains": {"items": items}})
    if name == "worker":
        ws.save_config({"brains": {"worker": {"model": None}}})
    elif name == "legume":
        ws.save_config({"brains": {"legume": {"enabled": False}}})
    elif name in brains.PROGRAMS:
        homestore.set_consent(name, False)
    return f"Removed {name} from the chain."


def add_local(ws: Workspace, role: str, model: str | None, say: Callable[[str], None], confirm: Callable[[str], bool],
              no_ollama: Callable[[], None] = lambda: None, pull: Callable[[list[str]], int] | None = None,
              install: Callable[[list[str]], int] | None = None) -> int:
    """Set up legume mode or the local worker. Asks before installing Ollama or downloading a model, and says the size.
    `install` runs the installer; without it (a chat, say) mishmish only says how to install Ollama."""
    say("  Legume mode is a small caretaker that runs on this computer." if role == "legume"
        else "  The local worker is a bigger model on this computer, with normal tools but never less than careful.")
    if legume.installed_models(ws) is None:
        if not shutil.which("ollama"):
            plan = legume.installer()
            if plan is None or install is None:
                say(f"Ollama runs local models and isn't installed. Get it from {legume.DOWNLOAD_PAGE}, then run this again.")
                no_ollama()
                return 1
            if not confirm(f"Ollama runs local models and isn't installed. Install it now {plan.how}?"):
                say(f"Nothing was changed. You can also get Ollama from {legume.DOWNLOAD_PAGE}.")
                return 1
            say("Installing Ollama. This needs the internet and can take a few minutes.")
            if install(plan.command) != 0 or not shutil.which("ollama"):
                say(f"✗ Ollama didn't install. If it needed your password, run `mishmish brain legume` in a terminal; or "
                    f"get it from {legume.DOWNLOAD_PAGE}, then try again.")
                return 1
            say("✓ Ollama is installed.")
        say("Starting Ollama…")
        if not legume.start_server(ws):
            say("Ollama is installed but didn't start. Start it with `ollama serve` (or open the app), then run this again.")
            return 1
    ram = legume.ram_gb()
    size = None
    if not model:
        if role == "legume":
            computer = legume.machine()
            best = legume.recommended(computer)
            if best is None:
                say(f"This computer has {computer.summary()}, which is too little for a model I'd recommend.")
                return 1
            model, size = best.name, best.size
            say(f"This computer has {computer.summary()}. I recommend {model}: {best.blurb}.")
        else:
            pick = legume.recommend(ram, legume.WORKER_MODELS)
            if pick is None:
                say(f"This computer has about {ram or 0:.0f} GB of memory, which is too little for a model I'd recommend.")
                return 1
            model, size = pick
            say(f"This computer has about {ram:.0f} GB of memory. I recommend {model}.")
    elif role == "legume":
        size = next((m.size for m in legume.LEGUME_CATALOG if m.name == model), None)
    models = legume.installed_models(ws) or {}
    if model not in models:
        about = f" (about {size:g} GB)" if size else ""
        if not confirm(f"Download {model}{about}?"):
            say("Nothing was changed.")
            return 1
        exe = shutil.which("ollama")
        run = pull or (lambda command: subprocess.run(command).returncode)
        say(f"Downloading {model}{about}. This can take a few minutes.")
        if not exe or run([exe, "pull", model]) != 0:
            say(f"✗ Couldn't download {model}.")
            return 1
    ok, detail = legume.tool_call_test(ws, model)
    say(f"{'✓' if ok else '✗'} {detail}")
    if not ok:
        say("It must be able to call tools, so it wasn't added. Nothing was changed.")
        return 1
    ws.save_config({"brains": {role: {"model": model, **({"enabled": True, "offered": model} if role == "legume" else {})}}})
    say(f"Added {model} as {'legume mode' if role == 'legume' else 'the local worker'}.")
    return 0


def legume_text(ws: Workspace) -> str:
    return "\n".join(legume.choice_lines(ws) + [
        f"When a real brain is back, mishmish {legume.RESUME_WORDS[legume.resume_mode(ws)]}.",
        "Choose with /legume N (or a model's name), /legume off to turn it off, /brain resume ask|auto|off."])


def choose_legume(ws: Workspace, choice: str, say: Callable[[str], None], confirm: Callable[[str], bool] = lambda q: True,
                  pull: Callable[[list[str]], int] | None = None, install: Callable[[list[str]], int] | None = None) -> int:
    """`/legume N`: choosing a model from the list counts as agreeing to its download."""
    if choice.strip().lower() == "off":
        say(remove(ws, "legume"))
        return 0
    if choice.strip().lower() in ("on", "best", "recommended"):
        model = None
    else:
        try:
            model = legume.pick(choice, ws)
        except ValueError as e:
            say(str(e))
            return 1
    ws.save_config({"brains": {"legume": {"enabled": True}}})
    return add_local(ws, "legume", model, say, confirm, pull=pull, install=install)


def offer_better_legume(ws: Workspace, ask: Callable[[str], str], say: Callable[[str], None],
                        install: Callable[[list[str]], int] | None = None, pull: Callable[[list[str]], int] | None = None) -> None:
    """Once per recommendation (so once after an update): this computer can carry a better legume model than it has."""
    try:
        best = legume.upgrade_offer(ws)
    except Exception:
        return  # an offer must never stop mishmish from starting
    if best is None:
        return
    current = legume.current_model(ws)
    legume.mark_offered(ws, best.name)
    if current:
        say(f"🌱 Legume mode keeps me answering when every brain is out. It uses {current}, but this computer can run "
            f"{best.name} ({best.size:g} GB): {best.blurb}.")
    else:
        say(f"🌱 Legume mode keeps me answering when every brain is out, and finishes your work once one is back. It isn't "
            f"set up yet. This computer can run {best.name} ({best.size:g} GB): {best.blurb}.")
    try:
        answer = ask("Set it up now, choose another model, or later? [yes/choose/later] ").strip().lower()
        if answer in ("c", "choose"):
            say(legume_text(ws))
            answer = ask("Which one? (a number, or Enter for later) ").strip()
            if not answer:
                answer = "later"
            else:
                choose_legume(ws, answer, say, lambda question: ask(question + " [y/N] ").strip().lower() in ("y", "yes"),
                              pull, install)
                return
        if answer in ("y", "yes"):
            add_local(ws, "legume", best.name, say, lambda question: ask(question + " [y/N] ").strip().lower() in ("y", "yes"),
                      pull=pull, install=install)
            return
    except (EOFError, KeyboardInterrupt):
        pass
    say("You can choose any time: /legume in the chat, or mishmish brain legume.")


# ----------------------------------------------------------------------------- chat: /brain
CHAT_USAGE = ("/brain                    show the chain\n"
              "/brain usage              show quotas and when they were checked\n"
              "/brain refresh            refresh subscription quotas\n"
              "/brain mode auto|ask|off  how switching behaves\n"
              "/brain preset auto|best|economy|private|off  what matters when brains are chosen (private: only this computer)\n"
              "/brain why                why each brain is where it is\n"
              "/brain results [on|off]   how each brain did on tracked work, and whether that may change the order\n"
              "/brain price [NAME IN OUT|off]  what a million tokens of a paid brain cost, for economy\n"
              "/brain use NAME           prefer a brain\n"
              "/brain order A B C        change the order\n"
              "/brain chain A B C        use only these brains, in this order (off = automatic)\n"
              "/brain level everyday|strong|off  the same model level on every brain (Sonnet/sol, Opus/astra)\n"
              "/brain block NAME         never use it in this project\n"
              "/brain enable|disable NAME[@ACCOUNT]   change which brains this project can use\n"
              "/brain unblock NAME       allow it again\n"
              "/brain queue [clear|run]  requests saved for a real brain; run finishes them now\n"
              "/brain queue adopt ID     take on a saved request that waits for your yes\n"
              "/brain legume [N|off]     this computer, and which local model legume mode uses (/legume)\n"
              "/brain resume ask|auto|off  what happens to the queue when a real brain is back\n"
              "/brain everywhere         use these brain settings in every project on this computer\n"
              "/brain list               every brain and the email each account is signed in as\n"
              "/brain account            list accounts (* = in use)\n"
              "/brain account KIND NAME [project]  switch account, e.g. claude_code personal\n"
              "/brain rename KIND OLD NEW  rename an account, e.g. claude_code personal home\n"
              "/brain login NAME [ACCOUNT]  sign in, in a private chat\n"
              "/brain doctor             check every brain (free)\n"
              "/brain drill              test the backups (uses a little allowance)")


def chat_command(ws: Workspace, text: str, private: bool = True, send: Callable[[str], None] = print, *, shared: bool = False,
                 asker: dict | None = None) -> str:
    """Handles `/brain ...` in the terminal, Telegram and Discord, for people those channels let in. `shared`: others than
    the owner can write here and read the answer, so it only says how the brains are doing. `asker`: channel, session, person and
    private of a chat app, so what you take on there gets that chat's rights and not the terminal's."""
    from . import quota_refresh

    if shared:
        words = text.lower().split()
        if words[0].lstrip("/!") != "brain" or words[1:]:
            return ("Only the owner can do that, on their computer or in a private chat with an account they linked "
                    "(mishmish owner). Here: /brain")
        return legume.status_text(ws)

    quota_action = quota_refresh.chat_request(text)
    if quota_action:
        return quota_refresh.chat_reply(ws, quota_action)
    if text.split()[0].lower() in ("/legume", "!legume"):  # a shortcut for /brain legume
        text = "/brain legume " + " ".join(text.split()[1:])
    words = text.split()[1:]
    action = words[0].lower() if words else ""
    args = words[1:]
    try:
        if action == "login" and args:
            return chat_login(ws, args[0], args[1] if len(args) > 1 else accounts.DEFAULT, private, send)
        if not action:
            return "\n".join(status_lines(ws) + [""] + chain_lines(ws) + ["", "All configured brains: /brain list"])
        if action == "list":
            return "\n".join(list_lines(ws))
        if action == "everywhere":
            return everywhere(ws)
        if action == "rename" and len(args) == 3:
            message, relogin = accounts.rename(ws, *args)
            forget_identities()
            return message + (f"\nSign in at the computer: {accounts.login_command(args[0], args[2])}" if relogin else "")
        if action == "account":
            return chat_account(ws, args)
        if action == "mode" and args:
            return set_mode(ws, args[0].lower())
        if action == "mode":
            return f"Switch mode: {brains.mode(ws)}.\n{CHAT_USAGE}"
        if action == "preset":
            return set_preset(ws, args[0]) if args else preset_text(ws)
        if action == "why":
            return why_text(ws)
        if action == "price":
            return set_price(ws, *args[:3]) if args else price_text(ws)
        if action == "results":
            return set_results(ws, args[0]) if args else brain_record.text(ws)
        if action == "use" and args:
            return use(ws, args[0])
        if action == "order" and args:
            return set_order(ws, args)
        if action == "level":
            return set_level(ws, args[0]) if args else f"Level: {brains.level(ws) or 'not set'}. Choose: /brain level everyday|strong|off"
        if action == "chain":
            if not args:
                return chain_text(ws)
            return clear_chain(ws) if [a.lower() for a in args] == ["off"] else set_chain(ws, args)
        if action == "block" and args:
            return block(ws, args[0])
        if action in ("enable", "disable") and args:
            return set_project_brain(ws, args[0], action == "enable")
        if action == "unblock" and args:
            return block(ws, args[0], False)
        if action == "doctor":
            return "\n".join(doctor_lines(ws)) or "No brains."
        if action == "queue" and args[:1] == ["run"]:
            legume.check_can_run(ws)
            ws.update_brain_state({"queue_asked": 0})  # so the next message asks again
            return "Send me any message (for example “go on”) and I'll ask before finishing what's queued."
        if action == "queue" and args[:1] == ["adopt"]:
            return legume.adopt(ws, args[1] if len(args) > 1 else "", **(asker or {}))
        if action == "queue":
            return queue_text(ws, args[:1] == ["clear"])
        if action == "legume" and args:
            lines: list[str] = []

            def say(line: str) -> None:
                if line.startswith("Downloading"):  # minutes may pass: say so now, not at the end
                    send(line)
                else:
                    lines.append(line)

            choose_legume(ws, " ".join(args), say)
            return "\n".join(lines)
        if action == "legume":
            return legume_text(ws)
        if action == "resume" and args:
            return legume.set_resume_mode(ws, args[0])
        if action == "resume":
            return f"When a real brain is back, mishmish {legume.RESUME_WORDS[legume.resume_mode(ws)]}. Change it: /brain resume ask|auto|off"
        if action == "drill":
            lines: list[str] = ["This sends each backup one very small real message."]
            drill(ws, lines.append)
            return "\n".join(lines)
        return CHAT_USAGE
    except (ValueError, PermissionError) as e:
        return str(e)


def queue_text(ws: Workspace, clear: bool = False) -> str:
    items = legume.queued(ws)
    if clear:
        legume.clear_queue(ws)
        return f"Cleared {len(items)} queued request(s)."
    if not items:
        return "Nothing is queued."
    lines = []
    for i, item in enumerate(items, 1):
        lines.append(f"{i}. {printable(item['request'])}")
        why = legume.held(ws, item)
        if why:
            lines.append(f"   ⏸ Waits for your yes: {why}. To do it with your own rights: mishmish brain queue adopt "
                         f"{legume.request_id(item)} (/brain queue adopt ... in a chat)")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- models and check-ins
def set_models(ws: Workspace, name: str, everyday: str | None, strong: str | None, chat: str | None) -> str:
    if chat not in (None, "everyday", "strong"):
        raise ValueError("--chat is everyday or strong.")
    if name not in brains.KINDS:
        raise ValueError(f"Choose one of: {', '.join(brains.KINDS)}.")
    update = {k: v for k, v in (("everyday", everyday), ("strong", strong), ("chat", chat)) if v}
    if update:
        ws.save_config({"brains": {"models": {name: update}}})
    current = (brains.settings(ws).get("models") or {}).get(name) or {}
    return (f"{brains.LABELS.get(name, name)}: everyday {current.get('everyday') or 'default'}, "
            f"strong {current.get('strong') or 'default'}, chat uses {current.get('chat') or 'everyday'}.")


def set_checkins(ws: Workspace, on: bool) -> str:
    ws.save_config({"brains": {"free_checkins": on}})
    if on:
        return ("Check-ins now run on legume mode when it's ready, so they spend nothing. It has no shell or web, so a "
                "check that needs them is reported as skipped, never as passing.")
    return "Check-ins use your active brain's everyday model."


# ----------------------------------------------------------------------------- accounts
def use_account(ws: Workspace, kind: str, account: str, project_only: bool) -> str:
    if account not in accounts.all_accounts(kind):
        raise ValueError(f"No {kind} account called {account}. Add it: mishmish brain add {kind} --account {account}")
    if brains.chain_setting(ws):
        _to_front(ws, f"{kind}@{account}")
        return _use_account(ws, kind, account, project_only) + " It's now first in your list."
    return _use_account(ws, kind, account, project_only)


def _use_account(ws: Workspace, kind: str, account: str, project_only: bool) -> str:
    if project_only:
        current = dict(brains.settings(ws).get("accounts") or {})
        current[kind] = account
        ws.save_config({"brains": {"accounts": current}})
        return f"This project now uses {kind} account {account}."
    accounts.set_current(kind, account)
    pinned = accounts.project_choice(ws, kind)
    if pinned and pinned != account:  # you asked for this account, so this project's old pin must not quietly win
        ws.save_config({"brains": {"accounts": {kind: None}}})
        return (f"This computer now uses {kind} account {account}, and this project's own default ({pinned}) is cleared "
                f"so the switch takes effect here. Other projects keep theirs.")
    return f"This computer now uses {kind} account {account}, except in projects with their own default."


def account_lines(ws: Workspace, kind: str) -> list[str]:
    current = accounts.current(ws, kind)
    now = time.time()
    return [f"  {'*' if name == current else ' '} {accounts.summary(kind, name, now, resets=True)}"
            for name in accounts.all_accounts(kind)]


# ----------------------------------------------------------------------------- who is signed in
_IDENTITY_TTL = 60.0
_identities: dict[tuple[str, str], tuple[float, dict]] = {}


def _codex_identity(env: dict) -> dict:
    """Email and plan from the display claims of Codex's id_token. Nothing else is read, kept or shown."""
    import base64

    try:
        auth = json.loads((usage.codex_home(env or None) / "auth.json").read_text(encoding="utf-8"))
        part = str(auth["tokens"]["id_token"]).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return {}
    plan = (claims.get("https://api.openai.com/auth") or {}).get("chatgpt_plan_type")
    return {"email": claims.get("email"), "plan": plan}


def _claude_identity(ws: Workspace, env: dict) -> dict:
    exe = brains.program_path(ws, "claude_code")
    if not exe:
        return {}
    try:
        out = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                             env=auth.claude_env(env)).stdout
        data = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}
    if not data.get("loggedIn"):
        return {}
    return {"email": data.get("email"), "plan": data.get("subscriptionType"), "auth": data.get("authMethod")}


def identity(ws: Workspace, kind: str, account: str, now: float | None = None) -> dict:
    """{"email", "plan"} of a signed-in Codex or Claude Code account, or {} when signed out or unknown. Cached for a minute."""
    now = time.time() if now is None else now
    hit = _identities.get((kind, account))
    if hit and now - hit[0] < _IDENTITY_TTL:
        return hit[1]
    env = accounts.env_for(kind, account)
    found = _codex_identity(env) if kind == "codex" else _claude_identity(ws, env) if kind == "claude_code" else {}
    found = {k: str(v) for k, v in found.items() if v}
    _identities[(kind, account)] = (now, found)
    return found


def forget_identities() -> None:
    """A login just changed, so what we remember about who is signed in is out of date."""
    _identities.clear()


def sign_in_report(ws: Workspace, kind: str, account: str, wanted: str | None = None) -> list[str]:
    """Who you really signed in as. A browser reuses its own session, so that may not be who you meant."""
    forget_identities()
    email = identity(ws, kind, account).get("email")
    if not email:
        return []
    again = accounts.login_command(kind, account) + (" --email ADDRESS" if kind == "claude_code" else "")
    lines = [f"✓ Signed in as {email}."]
    if wanted and email.lower() != wanted.lower():
        lines.append(f"⚠ You asked for {wanted}, but this signed in as {email}. Switch account in your browser, then run: {again}")
    same = [a for a in accounts.all_accounts(kind) if a != account and (identity(ws, kind, a).get("email") or "").lower() == email.lower()]
    if same:
        lines.append(f"⚠ This is the same email as {', '.join(same)}, so this account adds no extra usage. "
                     f"To use a different one, switch account in your browser, then run: {again}")
    return lines


def accounts_to_offer(ws: Workspace, spec: BrainSpec) -> tuple[list[str], list[str]]:
    """When an account runs out: the other accounts that could really help, and why the rest can't.

    Only what's known to be useless is left out. The owner decides, so not being able to check is no reason to hide one.
    """
    email = (identity(ws, spec.kind, spec.account).get("email") or "").lower()
    useful, left_out = [], []
    for name in accounts.all_accounts(spec.kind):
        if name == spec.account:
            continue
        alternative = replace(spec, account=name)
        if brains.project_disabled(ws, alternative):
            left_out.append(f"{name} is disabled in this project")
        elif login_ok(ws, alternative) is False:
            left_out.append(f"{name} isn't signed in ({accounts.login_command(spec.name, name)})")
        elif email and (identity(ws, spec.kind, name).get("email") or "").lower() == email:
            left_out.append(f"{name} has the same email as {spec.account}, so it shares its limits")
        else:
            state = brains.health(ws, alternative)
            if state.status == "cooling":
                left_out.append(f"{name} is {brains.describe_health(alternative, state)}")
            else:
                useful.append(name)
    return useful, left_out


ACCOUNT_SERVICE = {"claude_code": "Claude", "codex": "ChatGPT"}  # what people call the account they sign in with


def second_account_offer(ws: Workspace) -> dict | None:
    """Asked once per computer: would the main brain like another account to fall back on?

    Only for Codex and Claude Code, once the normal login is signed in, and while it is still the only account.
    """
    kind = brains.main_kind(ws)
    if kind not in accounts.ENV_VAR or homestore.answered(f"second_account:{kind}"):
        return None
    if accounts.all_accounts(kind) != [accounts.DEFAULT]:
        return None
    email = identity(ws, kind, accounts.DEFAULT).get("email")
    return {"kind": kind, "label": brains.LABELS[kind], "service": ACCOUNT_SERVICE[kind], "email": email} if email else None


def second_account_answered(kind: str) -> None:
    homestore.set_answered(f"second_account:{kind}")


def list_lines(ws: Workspace) -> list[str]:
    """Every brain that is set up, and for the program ones each account with the email it is signed in as."""
    chain = resolve_chain(ws)
    place = {s.project_entry: i for i, s in enumerate(chain, 1)}
    rows = [("BRAIN", "ACCOUNT", "SIGNED IN AS", "PLAN", "IN CHAIN")]
    for spec in brains.project_inventory(ws):
        slot = place.get(spec.project_entry)
        project = f"#{slot}" if slot else "disabled" if brains.project_disabled(ws, spec) else "available"
        if spec.kind in brains.PROGRAMS:
            who = identity(ws, spec.kind, spec.account)
            current = accounts.current(ws, spec.kind)
            rows.append((spec.label, spec.account + (" *" if spec.account == current else ""),
                         who.get("email") or "sign-in unknown", who.get("plan") or "-", project))
        elif spec.kind in brains.API_KINDS:
            cap = f"API key, ${spec.cap_usd:g}/month cap" if spec.cap_usd else "API key"
            rows.append((spec.label, "-", cap, "-", project))
        elif spec.is_local:
            rows.append((spec.label, "-", "local, no account", "-", project))
    widths = [max(len(r[i]) for r in rows) for i in range(5)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows]
    return lines + ["", "* = the default account. Enable, disable or use first: mishmish brain enable|disable|use NAME[@ACCOUNT]"]


def chat_account(ws: Workspace, args: list[str]) -> str:
    """`/brain account` lists; `/brain account claude_code personal [project]` switches. Takes effect on the next message."""
    project_only = bool(args) and args[-1].lower() == "project"
    args = args[:-1] if project_only else args
    kinds = list(accounts.ENV_VAR)
    if not args:
        lines = []
        for kind in kinds:
            lines.append(f"{brains.LABELS[kind]} ({kind}):")
            lines += account_lines(ws, kind)
        return "\n".join(lines + ["", "Switch: /brain account KIND NAME [project]"])
    if len(args) == 1:  # a bare name works when only one kind has it
        matches = [k for k in kinds if args[0] in accounts.all_accounts(k) and args[0] != accounts.DEFAULT]
        if len(matches) != 1:
            raise ValueError("Say which brain: /brain account claude_code NAME or /brain account codex NAME.")
        args = [matches[0], args[0]]
    kind, name = args[0], args[1]
    if kind not in kinds:
        raise ValueError(f"Only {' and '.join(kinds)} have accounts.")
    message = use_account(ws, kind, name, project_only)
    expected = active_brain(ws)
    if expected and (expected.kind, expected.account) != (kind, name):
        return message + f" Next brain is {expected.project_entry}. To switch here, use /brain use {kind}@{name}."
    return message + " It applies from the next message."


def chat_login(ws: Workspace, name: str, account: str, private: bool, send: Callable[[str], None]) -> str:
    """Sign-ins from a chat run the vendor's own command. Links only go to the paired owner, and never into a group."""
    if not private:
        return "For safety, I only handle sign-ins in a private chat with you."
    accounts.require(name, account)
    env = accounts.env_for(name, account)
    if name != "codex":
        return f"This sign-in has to finish at the computer. Run this there:\n{accounts.login_command(name, account)}"
    exe = brains.program_path(ws, "codex")
    if not exe:
        return "Codex isn't installed."

    def relay() -> None:
        try:
            proc = subprocess.Popen([exe, "login", "--device-auth"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, env={**os.environ, **env})
        except OSError as e:
            send(f"Couldn't start the sign-in: {e}")
            return
        for line in proc.stdout:
            if line.strip():
                send(line.strip())
        send("✓ Codex is signed in." if proc.wait() == 0 else "✗ That sign-in didn't finish.")

    threading.Thread(target=relay, daemon=True, name="mishmish-login").start()
    return "Starting Codex's own sign-in. I'll send you its link and code here."


def best_request(text: str) -> tuple[str, str] | None:
    """Recognize explicit account requests, never text returned by a model."""
    text = text.strip()
    match = re.fullmatch(r"/brain best(?:\s+(claude(?:[ _-]code)?|codex))?(?:\s+(.*))?", text, re.I | re.S)
    if match:
        if not match[1]:
            return "", ""
        return ("codex" if match[1].lower() == "codex" else "claude_code"), (match[2] or "").strip()
    match = re.fullmatch(
        r"((?:work on|continue|implement|build|fix|run|finish|start) .+?)\s+(?:using|with) "
        r"(claude[ _-]code|codex)(?: account)? (?:with|that has|that have) (?:the )?"
        r"most (?:remaining )?(?:allowance|quota|usage)(?: left)?[.!]?", text, re.I)
    if match:
        return ("codex" if match[2].lower() == "codex" else "claude_code"), match[1]
    return None


def use_here(ws: Workspace, name: str) -> str:
    """Local CLI and dashboard selection. Keep the old controls for non-subscription providers."""
    kind, _ = brains.parse_entry(_resolve_entry(name))
    if kind not in brains.PROGRAMS:
        return use(ws, name)
    spec = select_project_account(ws, name)
    return selection_notice(ws, spec)


def selection_notice(ws: Workspace, spec: BrainSpec, *, task: bool = False, left: int | None = None) -> str:
    notice = f"Selected {spec.project_entry} for this project."
    if left is not None:
        notice += f" {left}% left in its tightest quota window."
    if not task:
        expected = active_brain(ws)
        if expected and expected.key != spec.key:
            notice += f" Current failover rules would use {expected.project_entry} next."
    return notice


def select_project_account(ws: Workspace, target: str, *, verify_login: bool = True) -> BrainSpec:
    """Choose a concrete account and its provider together without touching computer-wide preferences."""
    kind, account = brains.parse_entry(_resolve_entry(target))
    if kind not in brains.PROGRAMS:
        raise ValueError("Choose Codex, Claude Code or a configured account with /brain list.")
    if presets.private_now(ws):
        raise ValueError("Private is on, so no account elsewhere is asked. To change that: mishmish brain preset off")
    account = account or accounts.current(ws, kind)
    entry = f"{kind}@{account}"
    spec = next((s for s in brains.project_inventory(ws) if s.project_entry == entry), None)
    if not spec:
        raise ValueError(f"Set up {entry} first. See /brain list.")
    state = brains.health(ws, spec)
    if not state.ok:
        raise ValueError(f"{entry} is unavailable: {brains.describe_health(spec, state)}.")
    if brains.project_disabled(ws, spec):
        raise ValueError(f"{entry} is disabled here. Enable it first with /brain enable {entry}.")
    if verify_login and login_ok(ws, spec) is not True:
        raise ValueError(f"Could not verify {entry}. Check /brain doctor.")
    with ws._lock:
        ws.reload()
        if brains.project_disabled(ws, spec):
            raise ValueError(f"{entry} is disabled here. Enable it first with /brain enable {entry}.")
        before = ws.own_local_section("brains")
        chain = brains.chain_setting(ws)
        updates = {"accounts": {kind: account}, "prefer": entry,
                   "enabled": list(dict.fromkeys([*brains.enabled_entries(ws), entry]))}
        if not chain:
            # A project pin must not remove the previous provider login from automatic failover.
            for old in resolve_chain(ws):
                if old.kind == kind and old.project_entry not in updates["enabled"]:
                    updates["enabled"].append(old.project_entry)
        if chain:
            # Preserve a bare provider's former account as a fallback when its default moves.
            previous = f"{kind}@{accounts.current(ws, kind)}"
            remaining = [previous if e == kind else e for e in chain]
            updates["chain"] = list(dict.fromkeys([entry, *remaining]))
        ws.save_config({"brains": updates})
        try:
            resolved = resolve_chain(ws)
            if not resolved or resolved[0].project_entry != entry or accounts.current(ws, kind) != account:
                raise ValueError(f"Could not activate {entry}. Restored previous settings.")
            return resolved[0]
        except Exception:
            ws.replace_local_section("brains", before)
            raise


def prefer_best(ws: Workspace, kind: str) -> tuple[BrainSpec, int]:
    """Apply the owner's choice to this project only, then verify the resolved account."""
    from . import quota_refresh

    if presets.private_now(ws):
        raise ValueError("Private is on, so no account elsewhere is asked. To change that: mishmish brain preset off")
    if kind not in brains.PROGRAMS:
        raise ValueError("Use /brain best claude_code or /brain best codex, optionally followed by a task.")
    if quota_refresh.is_stale(ws):
        quota_refresh.refresh(ws, lambda _: None)
    now = time.time()
    candidates = []
    for spec in brains.project_inventory(ws):
        if spec.kind != kind or brains.project_disabled(ws, spec) or not brains.health(ws, spec, now).ok:
            continue
        reading = homestore.usage(spec.key) or {}
        if now - (reading.get("checked_at") or 0) > quota_refresh.STALE_AFTER:
            continue
        windows = usage.live_windows(reading, now, model=spec.model)
        left = min((usage.percent_left(w["used_percent"]) for w in windows), default=0)
        if left > 0:
            candidates.append((left, spec))
    for left, spec in sorted(candidates, key=lambda pair: -pair[0]):
        if login_ok(ws, spec) is not True:
            continue
        return select_project_account(ws, spec.project_entry, verify_login=False), left
    raise ValueError("No eligible signed-in account has verified remaining quota. Check /brain refresh.")
