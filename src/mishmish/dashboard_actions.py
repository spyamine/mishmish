"""Everything you can do from the dashboard that isn't chat or files. Each action calls what the CLI command calls, so the
two can't disagree, and `tests/test_dashboard_parity.py` fails when a new command has no way to be done here."""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from . import accounts, auth, brain_cli, brain_record, brains, chat_settings, experience, gitsetup, heartbeat, homestore, learning, legume, levels, owner, policy, presets, privacy, quota_refresh, safety, schedule, updater, usage, whatsnew
from .brain_cli import active_brain, model_text, usage_text
from .brains import BrainSpec, resolve_chain
from .channels import manager as channels
from .help import TOPICS
from .workspace import DEFAULT_CONFIG, DEFAULT_MODELS, Workspace, split_local

Say = Callable[[str], None]
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SAFETY_CHANNELS = ("terminal", "telegram", "discord", "dashboard", "heartbeat", "cli", "python-api")
PROVIDER_CHOICES = ("claude_code", "codex", "anthropic", "openai")
CHANNEL_GUIDES_LINKS = {"telegram": "https://t.me/BotFather", "discord": "https://discord.com/developers/applications"}


def relay(say: Say) -> Callable[..., subprocess.CompletedProcess]:
    """A stand-in for subprocess.run that shows a program's output on the page rather than in a terminal nobody is watching."""

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", **kwargs)
        for line in proc.stdout:
            line = ANSI.sub("", line).strip()
            if line:
                say(line)
        return subprocess.CompletedProcess(command, proc.wait())

    return run


# ----------------------------------------------------------------------------- brains
def _brain_row(ws: Workspace, spec: BrainSpec, active: BrainSpec | None, now: float) -> dict:
    state = brains.health(ws, spec, now)
    return {"name": spec.name, "entry": spec.project_entry, "label": spec.label, "kind": spec.kind, "role": spec.role, "account": spec.account,
            "model": model_text(ws, spec), "usage": usage_text(spec, now, ws), "status": state.status, "ok": state.ok,
            "word": "active" if spec == active and state.ok else brains.describe_health(spec, state, now),
            "active": spec == active, "cap": spec.cap_usd}


def _anthropic_ready(ws: Workspace) -> bool:
    return bool(ws.credential("anthropic_api_key")) or ws.config["anthropic"].get("auth") == "oauth"


def _openai_ready(ws: Workspace) -> bool:
    return bool(ws.credential("openai_api_key") or ws.config["openai"].get("base_url"))


def brains_view(ws: Workspace) -> dict:
    now = time.time()
    cfg = brains.settings(ws)
    chain = resolve_chain(ws)
    active = active_brain(ws)
    in_chain = {s.name for s in chain}
    blocked = [str(b) for b in cfg.get("blocked") or []]
    items = cfg.get("items") if isinstance(cfg.get("items"), dict) else {}
    local_ok = legume.installed_models(ws) is not None
    known = []
    for program in brains.PROGRAMS:
        known.append({"name": program, "label": brains.LABELS[program], "type": "program", "installed": bool(brains.program_path(ws, program)),
                      "consent": homestore.consent(program), "in_chain": program in in_chain})
    for kind in brains.API_KINDS:
        ready = _anthropic_ready(ws) if kind == "anthropic" else _openai_ready(ws)
        known.append({"name": kind, "label": brains.LABELS[kind], "type": "api", "ready": ready, "in_chain": kind in in_chain,
                      "cap": (items.get(kind) or {}).get("cap_usd") if isinstance(items.get(kind), dict) else None,
                      "price": items[kind]["price"] if presets.price(ws, kind) is not None else None})
    for name in ("legume", "worker"):
        known.append({"name": name, "label": brains.LABELS[name], "type": "local", "ollama": local_ok, "in_chain": name in in_chain})
    enabled = {s.project_entry for s in chain}
    rank = {s.project_entry: i for i, s in enumerate(chain)}  # 0 is home, the rest are backups in the order they are tried
    inventory = []
    emails: dict[str, str] = {}  # first enabled account seen for each email: later ones share its limits
    for spec in brains.project_inventory(ws):
        row = _brain_row(ws, spec, None, now)
        row["enabled"] = spec.project_entry in enabled
        row["rank"] = rank.get(spec.project_entry)
        row["disabled"] = brains.project_disabled(ws, spec)
        row["can_enable"] = row["status"] != "missing"
        if spec.kind in brains.PROGRAMS:
            identity = brain_cli.identity(ws, spec.kind, spec.account)
            row["email"], row["plan"] = identity.get("email"), identity.get("plan")
            row["label"] = brains.key_label(spec.project_entry)
            email = (identity.get("email") or "").lower()
            if email and row["enabled"]:
                row["shares_limits_with"] = emails.get(email)
                emails.setdefault(email, row["label"])
            reading = homestore.usage(spec.key) or {}  # _brain_row refreshes Codex from its logs first
            windows = usage.live_windows(reading, now, model=spec.model)
            block = usage.claude_block(reading, now, model=spec.model)
            row["quota"] = [{"label": usage.window_label(w), "used": w["used_percent"],
                             "remaining": usage.percent_left(w["used_percent"]), "reset": w.get("resets_at"),
                             "blocked": bool(block and usage.window_label(w) == block[0])} for w in windows]
            if block and not any(w["blocked"] for w in row["quota"]):
                row["quota"].insert(0, {"label": block[0], "used": None, "remaining": None, "reset": block[1], "blocked": True})
            row["quota_checked_at"] = reading.get("checked_at")
        elif spec.kind in brains.API_KINDS:
            row["can_enable"] = _anthropic_ready(ws) if spec.kind == "anthropic" else _openai_ready(ws)
        inventory.append(row)
    return {
        "preset": presets.chosen(ws), "presets": presets.WORDS, "why": presets.explain(ws), "private_limits": presets.STAYS,
        "results": {"on": brain_record.in_use(ws), "says": brain_record.explain(ws), "rows": brain_record.record(ws)},
        "mode": brains.mode(ws), "modes": list(brains.MODES), "chain": [_brain_row(ws, s, active, now) for s in chain],
        "inventory": inventory,
        "usage_refresh_at": homestore.read().get("usage_refresh_at"),
        "usage_refreshing": quota_refresh.refresh_if_stale(ws),
        "known": known, "blocked": blocked, "prefer": cfg.get("prefer"), "free_checkins": bool(cfg.get("free_checkins")),
        "pending_consent": [{"program": p, "label": brains.LABELS[p]} for p in brains.pending_consent(ws)],
        "queue": [{"id": legume.request_id(item), "text": safety.printable(item["request"]), "held": legume.held(ws, item)}
                  for item in legume.queued(ws)],
        "accounts": {kind: [{"name": name, "current": name == accounts.current(ws, kind), "summary": accounts.summary(kind, name),
                             "email": brain_cli.identity(ws, kind, name).get("email"), "plan": brain_cli.identity(ws, kind, name).get("plan")}
                            for name in accounts.all_accounts(kind)] for kind in brains.PROGRAMS},
        "account_offer": brain_cli.second_account_offer(ws), "scope": brain_cli.scope(ws),
        "chain_list": brains.chain_setting(ws), "entries": _chain_entries(ws), "level": brains.level(ws),
        "levels": list(levels.LEVELS), "change_settings": chat_settings.enabled(ws), "changes": chat_settings.recent(ws),
        "models": {kind: brains._models(ws, kind) for kind in brains.KINDS},
        "main_auth": ws.config["anthropic"].get("auth"), "kinds": list(brains.KINDS), "programs": list(brains.PROGRAMS),
        "providers": list(PROVIDER_CHOICES), "provider": ws.config.get("provider"),
    }


def _chain_entries(ws: Workspace) -> list[dict]:
    """Everything that could go in the owner's list, as the list stores it."""
    out = []
    for kind in brains.PROGRAMS:
        if not brains.program_path(ws, kind):
            continue
        out.append({"entry": kind, "label": f"{brains.LABELS[kind]} (the account in use)"})
        out += [{"entry": f"{kind}@{name}", "label": brains.key_label(f"{kind}@{name}", True)} for name in accounts.all_accounts(kind)]
    cfg = brains.settings(ws)
    out += [{"entry": kind, "label": brains.LABELS[kind]} for kind in brains.API_KINDS
            if brains._cap((cfg.get("items") or {}).get(kind)) is not None]
    if isinstance(cfg.get("worker"), dict) and cfg["worker"].get("model"):
        out.append({"entry": "worker", "label": brains.LABELS["worker"]})
    return out + [{"entry": "legume", "label": brains.LABELS["legume"]}]


def brain_action(ws: Workspace, action: str, body: dict) -> dict:
    """The quick ones: each returns the sentence the CLI would have printed, for the page to show."""
    name = str(body.get("name") or "")
    if action == "resume":
        return {"message": legume.set_resume_mode(ws, str(body.get("mode") or "")), **brains_view(ws)}
    if action == "legume-later":
        offer = legume.upgrade_offer(ws)
        if offer:
            legume.mark_offered(ws, offer.name)
        return {"message": "Fine. You can choose a legume model here any time.", **brains_view(ws)}
    if action == "account-offer-later":
        brain_cli.second_account_answered(brains.main_kind(ws))
        return {"message": "Fine. You can add another account in the Accounts card any time.", **brains_view(ws)}
    if action == "mode":
        message = brain_cli.set_mode(ws, str(body.get("mode") or ""))
    elif action == "results":
        message = brain_cli.set_results(ws, "on" if body.get("on") is True else "off")
    elif action == "price":
        message = brain_cli.set_price(ws, name, *(("off",) if body.get("off") else (str(body.get("input", "")), str(body.get("output", "")))))
    elif action == "preset":
        message = brain_cli.set_preset(ws, str(body.get("preset") or ""))
    elif action == "use":
        if body.get("project") and name in (*brains.API_KINDS, "worker", "legume"):
            message = brain_cli.set_project_brain(ws, name, True, first=True)
        else:
            message = brain_cli.use_here(ws, name)
    elif action in ("enable", "disable"):
        message = brain_cli.set_project_brain(ws, name, action == "enable")
    elif action == "order":
        message = brain_cli.set_order(ws, [str(n) for n in body.get("names") or []], project=bool(body.get("project"))).split("\n")[0]
    elif action == "settings-undo":
        message = chat_settings.undo(ws, str(body.get("id") or "") or None)
    elif action == "level":
        message = brain_cli.set_level(ws, str(body.get("level") or "off"))
    elif action == "chain":
        text = brain_cli.clear_chain(ws) if body.get("off") else brain_cli.set_chain(ws, [str(e) for e in body.get("entries") or []])
        message = "\n".join(line for line in text.splitlines() if not line.startswith("  "))  # the card shows the chain itself
    elif action == "block":
        message = brain_cli.block(ws, name, True)
    elif action == "unblock":
        message = brain_cli.block(ws, name, False)
    elif action == "remove":
        message = brain_cli.remove(ws, name)
    elif action == "consent":
        if name not in brains.PROGRAMS:
            raise ValueError(f"{name} isn't a program mishmish asks about.")
        homestore.set_consent(name, bool(body.get("allow")))
        message = f"{brains.LABELS[name]} {'can now be used as a backup' if body.get('allow') else 'will not be used'} on this computer."
    elif action == "add":
        message = _add_brain(ws, name, body)
    elif action == "model":
        message = brain_cli.set_models(ws, name, body.get("everyday") or None, body.get("strong") or None, body.get("chat") or None)
    elif action == "checkins":
        message = brain_cli.set_checkins(ws, bool(body.get("on")))
    elif action == "queue-adopt":
        message = legume.adopt(ws, str(body.get("id") or ""), channel="dashboard", session="dashboard")
    elif action == "queue-clear":
        message = brain_cli.queue_text(ws, clear=True)
    elif action == "account-rename":
        message, relogin = accounts.rename(ws, name, str(body.get("account") or ""), str(body.get("to") or ""))
        brain_cli.forget_identities()
        return {"message": message, "relogin": relogin, **brains_view(ws)}
    elif action == "everywhere":
        message = brain_cli.everywhere(ws)
    elif action == "account-use":
        message = brain_cli.use_account(ws, name, str(body.get("account") or ""), bool(body.get("project")))
    elif action == "account-remove":
        account = str(body.get("account") or "")
        message = accounts.remove(ws, name, account)
        brain_cli.forget_identities()
    else:
        raise KeyError(action)
    return {"message": message, "brains": brains_view(ws)}


def _add_brain(ws: Workspace, name: str, body: dict) -> str:
    if name in brains.API_KINDS:
        try:
            cap = float(body.get("cap"))
        except (TypeError, ValueError):
            raise ValueError("A paid brain needs a monthly cap: how many dollars at most?") from None
        key = str(body.get("key") or "").strip()
        ready = _anthropic_ready(ws) if name == "anthropic" else _openai_ready(ws)
        if not ready and not key:
            raise ValueError("This brain needs an API key.")
        if cap <= 0:
            raise ValueError("A paid brain needs a monthly cap above zero.")
        if key:
            ws.save_credentials(**{f"{name}_api_key": key})
        return brain_cli.add_api(ws, name, cap, body.get("model") or None)
    if name in brains.PROGRAMS:
        if not brains.program_path(ws, name):
            raise ValueError(f"{brains.LABELS[name]} isn't installed on this computer.")
        homestore.set_consent(name, True)
        return f"{brains.LABELS[name]} can now be used as a backup on this computer."
    raise ValueError("Add one of: legume, worker, anthropic, openai, codex, claude_code.")


def local_plan(ws: Workspace, role: str) -> dict:
    """What setting up a local brain would do, so you can say yes knowing the download size."""
    models = legume.installed_models(ws)
    ram = legume.ram_gb()
    pick = legume.recommend(ram, legume.LEGUME_MODELS if role == "legume" else legume.WORKER_MODELS)
    return {"role": role, "ollama_running": models is not None, "ollama_installed": bool(shutil.which("ollama")),
            "ram": ram, "model": pick[0] if pick else None, "size": pick[1] if pick else None,
            "downloaded": bool(pick and models and pick[0] in models)}


def legume_view(ws: Workspace) -> dict:
    """This computer, the legume models it can carry, and what happens to queued work when a real brain is back."""
    computer = legume.machine()
    models = legume.installed_models(ws)
    plan = legume.installer()
    best = legume.upgrade_offer(ws, computer, models)
    return {"machine": {"summary": computer.summary(), "ram": computer.ram, "free_disk": computer.free_disk,
                        "gpu": computer.gpu, "vram": computer.vram},
            "options": legume.options(ws, computer, models), "current": legume.current_model(ws, models),
            "enabled": any(s.role == "legume" for s in resolve_chain(ws)),
            "ollama_running": models is not None, "ollama_installed": bool(shutil.which("ollama")),
            "installer": plan.how if plan else None, "download_page": legume.DOWNLOAD_PAGE,
            "resume": legume.resume_mode(ws), "resume_modes": list(legume.RESUME_MODES),
            "resume_words": dict(legume.RESUME_WORDS), "queued": len(legume.queued(ws)),
            "offer": {"name": best.name, "size": best.size, "blurb": best.blurb} if best else None}


def choose_legume_task(ws: Workspace, choice: str, install: bool, say: Say) -> bool:
    """You chose on the page, after seeing the size, and said whether Ollama may be installed."""
    run = relay(say)
    installer = (lambda command: run(command).returncode) if install else None
    return brain_cli.choose_legume(ws, choice or "best", say, lambda question: True,
                                   pull=lambda command: run(command).returncode, install=installer) == 0


def add_local_task(ws: Workspace, role: str, model: str | None, say: Say) -> bool:
    """You already confirmed on the page, after seeing the size."""
    if role not in ("legume", "worker"):
        raise ValueError("Choose legume or worker.")
    run = relay(say)
    return brain_cli.add_local(ws, role, model, say, lambda question: True, pull=lambda command: run(command).returncode) == 0


def login_task(ws: Workspace, name: str, account: str | None, say: Say, email: str | None = None) -> bool:
    """The vendor's own sign-in, with its messages and links on the page. A new account gets its own folder first."""
    account = account or accounts.DEFAULT
    if name not in brains.PROGRAMS and name != "anthropic":
        raise ValueError(f"I don't know how to sign in to {name}.")
    if email:
        if name != "claude_code":
            raise ValueError("Only Claude Code can start a sign-in with a chosen email.")
        auth.check_email(email)  # before the folder exists, so a typo doesn't leave an empty account behind
    if account != accounts.DEFAULT:
        if not accounts.valid_name(account):
            raise ValueError("An account name uses letters, numbers, dashes and underscores.")
        accounts.add(name, account)
    run = relay(say)
    say("Starting the sign-in. If your browser doesn't open by itself, use the link below.")
    if name == "codex":
        ok = auth.codex_login(ws.config["codex"].get("command") or "codex", auth.is_headless(), accounts.env_for(name, account), run)
    elif name == "claude_code":
        ok = auth.claude_login(brains.claude_command(ws), accounts.env_for(name, account), run, email)
    else:
        profile = ws.config["anthropic"].get("profile") or "mishmish"
        ok = auth.anthropic_login(profile, auth.is_headless(), run)
        if ok:
            ws.save_config({"anthropic": {"auth": "oauth", "profile": profile}})
    if ok:
        homestore.clear_cooldown(f"{name}:{account}")
    if not ok:
        say(f"✗ That sign-in didn't finish. In a terminal, this always works: {accounts.login_command(name, account)}")
        return False
    report = brain_cli.sign_in_report(ws, name, account, email) if name in accounts.ENV_VAR else []
    for line in report or ["✓ Signed in."]:
        say(line)
    return True


def install_codex_task(ws: Workspace, say: Say) -> bool:
    from .installer import install_codex

    path = install_codex(ask=lambda question: True, run=relay(say), out=say)
    if path:
        ws.save_config({"codex": {"command": path}})
    return bool(path)


def set_main_brain(ws: Workspace, body: dict) -> dict:
    """`mishmish auth`: which brain is the main one, with an API key or an existing sign-in."""
    provider = str(body.get("provider") or "")
    if provider not in PROVIDER_CHOICES:
        raise ValueError(f"Choose one of: {', '.join(PROVIDER_CHOICES)}.")
    key = str(body.get("key") or "").strip()
    updates: dict[str, Any] = {"provider": provider}
    if provider == "anthropic":
        if body.get("method") == "oauth":
            profile = ws.config["anthropic"].get("profile") or "mishmish"
            if not auth.anthropic_profile_exists(profile):
                raise ValueError("Sign in to Claude first, then choose it.")
            updates["anthropic"] = {"auth": "oauth", "profile": profile}
        else:
            if key:
                ws.save_credentials(anthropic_api_key=key)
            elif not ws.credential("anthropic_api_key"):
                raise ValueError("Paste your Anthropic API key first.")
            updates["anthropic"] = {"auth": "api_key"}
    elif provider == "openai":
        base_url = str(body.get("base_url") or "").strip() or None
        if key:
            ws.save_credentials(openai_api_key=key)
        elif not ws.credential("openai_api_key") and not base_url:
            raise ValueError("Paste your OpenAI API key first, or give a compatible server's address.")
        updates["openai"] = {"base_url": base_url}
    elif not brains.program_path(ws, provider):
        raise ValueError(f"{brains.LABELS[provider]} isn't installed on this computer.")
    elif provider == "codex" and not auth.codex_logged_in(ws.config["codex"].get("command") or "codex", accounts.current_env(ws, "codex")):
        raise ValueError(f"Sign in to Codex first, then choose it: {accounts.login_command('codex', accounts.current(ws, 'codex'))}")
    elif provider == "claude_code" and not auth.claude_logged_in(brains.claude_command(ws), accounts.current_env(ws, "claude_code")):
        raise ValueError(f"Sign in to Claude Code first, then choose it: {accounts.login_command('claude_code', accounts.current(ws, 'claude_code'))}")
    updates["model"] = str(body.get("model") or "").strip() or DEFAULT_MODELS[provider]
    ws.save_config(updates)
    chain = resolve_chain(ws)
    message = f"{brains.LABELS[provider]} is now your main brain."
    if chain and chain[0].name != provider:
        message += f" {chain[0].label} is still used first, because you prefer it. Choose “Make home” to change that."
    return {"message": message, "brains": brains_view(ws)}


def doctor_task(ws: Workspace, prove: bool, say: Say) -> bool:
    lines = brain_cli.doctor_lines(ws)
    for line in lines or ["No brains."]:
        say(line.strip())
    ok = not any(line.strip().startswith("✗") for line in lines)
    if prove:
        from .providers.claude_code import prove_lockdown

        say("Running the real Claude Code against a malicious test project. This uses a small amount of allowance.")
        proven, ran = prove_lockdown(ws)
        say(("✓ Nothing hostile ran" if proven else "✗ Not proven") + (f": {', '.join(ran)} ran" if ran else ""))
        ok = ok and proven
    return ok


# ----------------------------------------------------------------------------- status line
def statusline_view(ws: Workspace) -> dict:
    """What the chat's status line shows, every element you can pick, and the custom ones waiting for your yes."""
    from . import statusline

    conf = statusline.settings(ws)
    bar = statusline.StatusBar(ws)
    bar.refresh()
    rows = [{"name": n, "what": what, "on": n in conf["items"], "custom": False} for n, what in statusline.ELEMENTS.items()]
    rows += [{"name": n, "what": item["command"], "on": n in conf["items"], "custom": True, "command": statusline.display(item["command"]),
              "approved": statusline.is_approved(item)} for n, item in conf["custom"].items()]
    rows += [{"name": n, "what": f"your label: {text}", "on": n in conf["items"], "custom": False, "label": True, "text": text}
             for n, text in conf["labels"].items()]
    return {"enabled": conf["enabled"], "elements": rows, "order": conf["items"],
            "preview": statusline.SEPARATOR.join(t for t, _ in bar.parts()) or "nothing to show yet",
            "default": statusline.DEFAULT_ITEMS}


def statusline_action(ws: Workspace, body: dict) -> dict:
    """Pressing a button here is the same as the /statusline command in the chat (and approving is the button)."""
    from . import statusline

    action = str(body.get("action") or "")
    try:
        if action == "enabled":
            statusline.save(ws, enabled=bool(body.get("value")))
        elif action == "items":
            items = body.get("items")
            if not isinstance(items, list):
                raise statusline.StatuslineError("Pick the elements to show.")
            statusline.set_items(ws, [str(i) for i in items])
        elif action == "add":  # the button says exactly what will run: pressing it is the approval
            name = str(body.get("name") or "").strip().lower()
            statusline.propose(ws, name, str(body.get("command") or ""))
            statusline.approve(ws, name)
        elif action == "approve":
            statusline.approve(ws, str(body.get("name") or ""), command=str(body.get("command") or ""))  # the text on the card
        elif action == "label":
            statusline.set_label(ws, str(body.get("name") or ""), str(body.get("text") or ""))
        elif action == "remove":
            name = str(body.get("name") or "")
            (statusline.remove_label if name in statusline.settings(ws)["labels"] else statusline.remove_custom)(ws, name)
        elif action == "reset":
            statusline.reset(ws)
        else:
            raise statusline.StatuslineError("Unknown status line action.")
    except statusline.StatuslineError as e:
        raise ValueError(str(e)) from None
    return statusline_view(ws)


# ----------------------------------------------------------------------------- other names to type
def aliases_view(ws: Workspace) -> dict:
    """The names this computer answers to, which open this project, and a free name to suggest for it."""
    from . import aliases

    rows = [{**row, "here": row["project"] == str(ws.root)} for row in aliases.listing()]
    return {"built_in": list(aliases.BUILT_IN), "aliases": rows, "can_add": aliases.bin_dir() is not None,
            "suggestion": None if any(r["here"] for r in rows) else aliases.suggestion(ws.project_root)}


def aliases_action(ws: Workspace, action: str, body: dict) -> dict:
    """The buttons on the Aliases card: the same as `mishmish alias add|remove`."""
    from . import aliases

    try:
        if action == "add":
            made = aliases.add(str(body.get("name") or ""), ws.root if body.get("project") else None)
            message = f"{made['name']} " + ("opens this project from any folder" if made["project"] else "is another name for mishmish")
        elif body.get("all"):
            message = f"Removed: {', '.join(aliases.remove_all()) or 'nothing'}"
        else:
            message = f"{aliases.remove(str(body.get('name') or ''))} is gone"
    except aliases.AliasError as e:
        raise ValueError(str(e)) from None
    return {**aliases_view(ws), "message": message}


# ----------------------------------------------------------------------------- voice messages
def voice_view(ws: Workspace) -> dict:
    """The Voice card: what runs, on what, whether it's downloaded, and the choices. The same as `mishmish voice`."""
    from . import voice

    conf, p = voice.settings(), voice.plan()
    return {"lines": voice.status_lines(ws), "engine": conf["engine"], "model": conf["model"], "device": conf["device"],
            "language": conf["language"], "ready": voice.is_ready(p), "plan_model": p.model, "where": p.where,
            "models": [{"name": m, "mb": mb} for m, mb in voice.MODELS.items()], "has_openai_key": bool(voice.openai_key(ws)),
            "disk": {key: voice.size_text(size) if size else "" for key, size in voice.disk_usage().items()}}


def voice_set(ws: Workspace, body: dict) -> dict:
    """One setting from the Voice card: `mishmish voice WORD VALUE`."""
    from . import voice

    word = str(body.get("word") or "")
    if word not in voice.SETTING_WORDS:
        raise ValueError(f"Choose one of: {', '.join(voice.SETTING_WORDS)}.")
    return {**voice_view(ws), "message": voice.change(word, str(body.get("value") or ""), ws)}


def voice_setup_task(ws: Workspace, say: Say) -> bool:
    """`mishmish voice setup`: install and download now, rather than at the first voice message."""
    from . import voice

    try:
        voice.prepare(say, ws)
    except voice.VoiceError as e:
        say(f"✗ {e}")
        return False
    say("✓ Voice is ready. " + voice.status_lines(ws)[0])
    return True


# ----------------------------------------------------------------------------- safety and heartbeat
def settings_updates(ws: Workspace, body: dict) -> dict:
    """The switches on the Garden page, which all take effect immediately."""
    updates: dict[str, Any] = {}
    if body.get("safety") in safety.MODES:
        safety.set_mode(ws, body["safety"])  # also tightens a channel's own, looser mode
        updates["safety"] = {"mode": body["safety"]}
    if isinstance(body.get("safety_timeout"), int) and not isinstance(body.get("safety_timeout"), bool):
        if body["safety_timeout"] < 1:
            raise ValueError("Give at least one second.")
        updates.setdefault("safety", {})["timeout_seconds"] = body["safety_timeout"]
    if body.get("reach") is not None:
        if body["reach"] not in ("project", "home", "everything"):
            raise ValueError("Choose one of: project, home, everything.")
        updates.setdefault("safety", {})["reach"] = body["reach"]  # saved on this computer only
    if isinstance(body.get("codex_full_access"), bool):  # saved on this computer only; a project's config can't set it
        updates["codex"] = {"bypass_sandbox": body["codex_full_access"]}
    if "profile" in body:
        from .permissions import PROFILES

        if body["profile"] not in PROFILES:
            raise ValueError("Unknown permission profile.")
        updates.setdefault("safety", {})["profile"] = body["profile"]
    if "codex_root" in body:
        if body["codex_root"] not in ("project", "workspace", "shell"):
            raise ValueError("Choose project, workspace or shell for Codex.")
        updates.setdefault("codex", {})["terminal_root"] = body["codex_root"]
    beat: dict[str, Any] = {}
    if isinstance(body.get("heartbeat"), bool):
        beat["enabled"] = body["heartbeat"]
    if body.get("heartbeat_every") is not None:
        every = int(body["heartbeat_every"])
        if every < heartbeat.MIN_MINUTES:
            raise ValueError(f"The heartbeat can't beat more often than every {heartbeat.MIN_MINUTES} minute.")
        beat["every_minutes"] = every
    if body.get("heartbeat_hours") is not None:
        hours = str(body["heartbeat_hours"]).strip()
        hours = "" if hours.lower() in ("all", "always") else hours
        heartbeat.parse_active_hours(hours)  # raises ValueError with a plain message
        beat["active_hours"] = hours
    if body.get("heartbeat_timezone") is not None:
        beat["timezone"] = str(body["heartbeat_timezone"]).strip()
        if beat["timezone"]:
            schedule.zone(beat["timezone"])  # the same
    if beat:
        updates["heartbeat"] = beat
    if isinstance(body.get("auto_recall"), bool):
        updates["experience"] = {"auto_recall": body["auto_recall"]}
    if updates:
        ws.save_config(updates)
    if isinstance(body.get("safety_channel"), dict):
        set_channel_safety(ws, str(body["safety_channel"].get("channel") or ""), str(body["safety_channel"].get("mode") or ""))
    return updates


def set_channel_safety(ws: Workspace, channel: str, mode: str) -> None:
    if channel not in SAFETY_CHANNELS:
        raise ValueError(f"Choose one of: {', '.join(SAFETY_CHANNELS)}.")
    if mode not in safety.MODES and mode != "default":
        raise ValueError(f"Choose one of: {', '.join(safety.MODES)}, default.")
    current = dict(ws.config["safety"].get("channels") or {})
    current.pop(channel, None)
    if mode != "default":
        current[channel] = mode
    ws.save_config({"safety": {"channels": None}})  # replace, not merge, so removals stick
    ws.save_config({"safety": {"channels": current}})


def safety_view(ws: Workspace) -> dict:
    cfg = ws.config["safety"]
    from . import permissions

    return {"profile": permissions.selected(ws), "effective_profile": permissions.profile(ws, "dashboard"),
            "access": policy.summary(ws),
            "mode": safety.mode_for(ws, None), "modes": list(safety.MODES), "timeout": int(cfg.get("timeout_seconds") or 600),
            "codex_root": ws.config["codex"].get("terminal_root", "shell"),
            "codex_full_access": bool(ws.config["codex"].get("bypass_sandbox")),
            "reach": cfg.get("reach") or "project", "read_paths": list(cfg.get("read_paths") or []),
            "channels": [{"channel": c, "effective": safety.mode_for(ws, c), "own": (cfg.get("channels") or {}).get(c)} for c in SAFETY_CHANNELS],
            "rules": [safety.describe_rule(rule) for rule in safety.rules(ws)]}


def remove_rule(ws: Workspace, index: int | None) -> dict:
    current = safety.rules(ws)
    if index is None:
        ws.save_config({"safety": {"rules": []}})
    else:
        if not 0 <= index < len(current):
            raise ValueError("That rule is gone already.")
        current.pop(index)
        ws.save_config({"safety": {"rules": current}})
    return safety_view(ws)


def beat_task(agent, say: Say) -> bool:
    say("Checking on the garden…")
    result = heartbeat.beat(agent, force=True)
    say(f"{result.outcome}: {result.message}")
    if result.delivered_to:
        say(f"Sent via {', '.join(result.delivered_to)}.")
    return result.outcome != heartbeat.UNKNOWN


# ----------------------------------------------------------------------------- channels
def channels_view(ws: Workspace) -> dict:
    from .cli import CHANNEL_GUIDES

    manager = channels.of(ws)
    status = channels.channel_status(ws, manager)
    for name, st in status.items():
        st["can_stop"] = manager.can_stop(name)
        st["pairing_code"] = manager.pairing_code(name) if st["waiting_for_pairing"] else None
        st["guide"] = CHANNEL_GUIDES[name]
        st["link"] = CHANNEL_GUIDES_LINKS[name]
        st["accounts"] = [account for account in owner.accounts(ws) if account["channel"] == name]
    return status


def review_account(ws: Workspace, body: dict) -> dict:
    if not isinstance(body.get("you"), bool):
        raise ValueError("Say whether this account is you.")
    said = (owner.link if body["you"] else owner.unlink)(ws, str(body.get("channel") or ""), body.get("id"))
    return {"message": said, "channels": channels_view(ws)}


def setup_channel(ws: Workspace, body: dict) -> dict:
    channel = str(body.get("channel") or "")
    token = str(body.get("token") or "").strip()
    if not token:
        raise ValueError("Paste the bot token first.")
    try:
        info = channels.configure_channel(ws, channel, token, str(body.get("webhook") or "").strip() or None)
    except channels.SetupError as e:
        raise ValueError(str(e)) from None
    return {"info": info, "channels": channels_view(ws)}


def toggle_channel(ws: Workspace, body: dict) -> dict:
    channel = str(body.get("channel") or "")
    if channel not in channels.CHANNELS:
        raise ValueError("Choose telegram or discord.")
    ws.save_config({channel: {"enabled": bool(body.get("enabled"))}})
    return channels_view(ws)


# ----------------------------------------------------------------------------- settings (`mishmish config`)
def _open_ended(path: str) -> bool:
    """A map that starts empty, like safety.channels: entries come and go, so it's one setting and not a shifting list."""
    node: Any = DEFAULT_CONFIG
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node == {}


def _flatten(node: dict, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for key, value in node.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict) and value and not _open_ended(path):
            out += _flatten(value, f"{path}.")
        else:
            out.append((path, value))
    return out


def _nested(key: str, value: Any) -> dict:
    update: dict = {}
    node = update
    parts = key.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value
    return update


def config_view(ws: Workspace) -> dict:
    rows = []
    for key, value in _flatten(ws.config):
        shared, _ = split_local(_nested(key, value))
        rows.append({"key": key, "value": value, "section": key.split(".")[0] if "." in key else "general", "where": "project" if shared else "this computer"})
    return {"settings": rows, "ignored": ws.ignored_shared_settings(), "notices": ws.pending_channel_notice()}


def set_config(ws: Workspace, key: str, value: Any) -> dict:
    known = dict(_flatten(ws.config))
    if key not in known:
        raise ValueError(f"There is no setting called {key}.")
    if isinstance(value, dict) or isinstance(known[key], dict):
        ws.save_config(_nested(key, None))  # replace, not merge, so removals stick
    ws.save_config(_nested(key, value))
    return config_view(ws)


def reset_conversations(ws: Workspace, rebirth: bool) -> dict:
    ws.wipe_sessions()
    if rebirth:
        ws.reset_bootstrap()
    return {"ok": True, "rebirth": rebirth}


# ----------------------------------------------------------------------------- git
def git_view(ws: Workspace, mode: str | None = None) -> dict:
    report = gitsetup.check(ws, mode)
    return {"in_git": report.in_git, "mode": report.mode, "ok": report.ok, "problems": report.problems, "fixes": report.fixes,
            "tracked_secrets": report.tracked_secrets, "personal": report.personal, "commit_hint": gitsetup.commit_hint(ws, report) if report.in_git else None,
            "imports": [{"name": name, "values": ws.reviewed_channel_import(name)} for name in ws.pending_channel_import()]}


def privacy_view(ws: Workspace) -> dict:
    return {"rows": [{**row, "hint": privacy.untrack_hint(ws, row["name"]) if row["state"] == privacy.IN_USE and row["tracked"] else None}
                     for row in privacy.report(ws)], "exposed": [row["name"] for row in privacy.exposed(ws)]}


def privacy_action(ws: Workspace, body: dict) -> dict:
    steps = {"copy": privacy.copy, "use": privacy.use,
             "restore": lambda w, name: privacy.restore(w, name, set_aside_newer=body.get("set_aside") is True)}
    if body.get("action") not in steps:
        raise ValueError("Choose copy, use or restore.")
    try:
        said = steps[body["action"]](ws, body.get("name"))
    except OSError as e:
        raise ValueError(f"Nothing was changed: {e}") from None
    return {"message": said, **privacy_view(ws)}


def git_action(ws: Workspace, body: dict) -> dict:
    mode = body.get("mode") if body.get("mode") in ("travel", "local") else None
    action = body.get("action")
    report = gitsetup.check(ws, mode)
    done: list[str] = []
    if action == "apply":
        if not report.in_git:
            ws.save_config({"git": {"mode": report.mode}})
        elif report.fixes:
            done = gitsetup.apply_fixes(ws, report)
        else:
            ws.save_config({"git": {"mode": report.mode}})
    elif action == "untrack":
        gitsetup.untrack(ws, report)
        done = ["Stopped tracking them. They stay on disk. Consider changing any key or token they contained."]
    elif action == "import":
        done = [f"Imported {name}." for name in ws.move_local_settings([str(body.get("name") or "")])]
    else:
        raise KeyError(str(action))
    return {**git_view(ws, mode), "done": done}


# ----------------------------------------------------------------------------- update and what's new
def update_view(check: bool = True) -> dict:
    install = updater.installed()
    view: dict[str, Any] = {"kind": install.kind, "commit": updater.short(install.commit), "ref": install.ref,
                            "source": str(install.source_dir) if install.source_dir else None, "available": False}
    if check and install.kind == "git":
        status = updater.check(install)
        view.update(available=status.available, latest=updater.short(status.latest), error=status.error,
                    following=status.ref)
        if status.available:
            view["changes"] = updater.changes(install.commit, status.latest)
    return view


def update_task(force: bool, say: Say, channel: str | None = None) -> bool:
    install = updater.installed()
    if install.kind == "editable":
        say(f"This mishmish runs straight from the source code in {install.source_dir or 'your checkout'}. Update it with git pull.")
        return False
    if install.kind == "git":
        try:
            install = updater.retarget(install, channel)
            install = replace(install, ref=updater.followed_ref(install))  # a release install goes to the newest release
        except RuntimeError as e:
            say(f"✗ {e}")
            return False
    command = updater.upgrade_command(install)
    if command is None:
        say("I don't know how this mishmish was installed, so I can't update it safely. Reinstall it from the project's page.")
        return False
    say(" ".join(command))
    if updater.run_upgrade(command, run=relay(say)) != 0:
        say("✗ The update didn't finish. Your current mishmish still works.")
        return False
    say("✓ Updated. Restart this dashboard and any running mishmish to use the new version.")
    return True


def whatsnew_view() -> dict:
    found = whatsnew.entries()
    return {"entries": [{"date": e.date, "title": e.title, "body": e.body} for e in found], "unseen": len(whatsnew.unseen(found))}


def help_view() -> list[dict]:
    return [{"key": key, "title": title, "body": body} for key, (title, body) in TOPICS.items()]


# ----------------------------------------------------------------------------- learning from chats
def preferences_view(ws: Workspace) -> list[dict]:
    return [{"trait": p.trait, "detail": p.detail, "learned": p.learned} for p in learning.preferences(ws)]


def forget_preference(ws: Workspace, trait: str) -> dict:
    if not learning.forget_preference(ws, trait):
        raise ValueError("I don't know that about you.")
    return {"preferences": preferences_view(ws)}


# ----------------------------------------------------------------------------- what it knows
def knowledge_view(ws: Workspace, view: str = "", query: str = "") -> dict:
    """Everything, as it is on disk now. `review`: only what waits for you."""
    from . import discovery, knowledge

    found = knowledge.catalog(ws, view if view in knowledge.VIEWS else "", query)
    waiting = [i for i in found if i.needs_review]
    rows = waiting if view == "review" else found
    return {"items": [{**i.as_dict(), "text": i.text[:600]} for i in rows[:300]], "total": len(rows), "waiting": len(waiting),
            "offer": discovery.offered(ws)}


def _page_words(text: str) -> str:
    """The same message, pointing at the page's buttons instead of commands."""
    for command, button in (("/knowledge take-back ID", "Make it only mine"), ("/knowledge undo", "Undo my last change"),
                            ("/knowledge review", "To review"), ("/knowledge discover", "Look around"), ("/knowledge forget ID", "Forget")):
        text = text.replace(command, f"“{button}”")
    return re.sub(r"/knowledge promote \S+( \S+\.md)*", "choose “To review” in the list", text)


def knowledge_action(ws: Workspace, body: dict) -> dict:
    """What you press on the page. It is you: the page opens only with your private link."""
    from . import knowledge

    action, item, ids = str(body.get("action", "")), str(body.get("id", "")), [str(i) for i in body.get("ids") or []]
    version, code = str(body.get("version") or ""), str(body.get("code") or "")
    does = {"correct": lambda: knowledge.correct(ws, item, str(body.get("text", "")), version), "forget": lambda: knowledge.forget(ws, item, version),
            "trust": lambda: knowledge.trust(ws, ids, code), "promote": lambda: knowledge.promote(ws, ids, code),
            "take-back": lambda: knowledge.take_back(ws, item), "undo": lambda: knowledge.undo(ws)}.get(action)
    allowed = policy.knowledge(ws, "dashboard")
    if not allowed.allowed:
        raise PermissionError(allowed.reason)
    if does is None:
        raise ValueError(f"Unknown action: {action}")
    try:
        return {"message": _page_words(does())}
    except knowledge.KnowledgeError as e:
        raise type(e)(_page_words(str(e))) from e


def discovery_action(ws: Workspace, body: dict) -> dict:
    from . import discovery

    allowed = policy.knowledge(ws, "dashboard")
    if not allowed.allowed:
        raise PermissionError(allowed.reason)
    if body.get("action") == "skip":
        return {"message": _page_words(discovery.skip(ws))}
    if body.get("action") == "accept":
        return {"message": _page_words(discovery.accept(ws, str(body.get("code") or "")))}
    raise ValueError("Choose accept or skip.")


def learn_task(ws: Workspace, say, factory=None) -> bool:
    """Read the project's docs and past chats with the real brain: for a project that worked for a while before it could learn."""
    spec = learning.main_spec(ws)
    if spec is None:
        say(learning.no_brain(ws))
        return False
    if not learning.history(ws) and not learning.unread_docs(ws):
        say("There are no past chats or new project docs to read yet.")
        return True
    found = learning.learn_from_history(ws, spec, say, factory)
    say(learning.summary(found))
    return True


# ----------------------------------------------------------------------------- lessons as files
def export_lessons(ws: Workspace) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        name = f"{ws.name.lower()}-experience.zip"
        path = experience.export(ws, Path(folder) / name)
        return {"name": name, "data": base64.b64encode(Path(path).read_bytes()).decode()}


def import_lessons(ws: Workspace, body: dict) -> dict:
    if body.get("data"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "import.zip"
            path.write_bytes(base64.b64decode(str(body["data"])))
            lessons, new_skills = experience.import_from(ws, path)
    else:
        source = str(body.get("path") or "").strip()
        if not source:
            raise ValueError("Choose a file, or give a folder.")
        lessons, new_skills = experience.import_from(ws, os.path.expanduser(source))
    return {"lessons": lessons, "skills": new_skills}


# ----------------------------------------------------------------------------- what needs you
def _knowledge_waiting(ws: Workspace) -> list[dict]:
    from . import discovery, knowledge

    found = []
    try:
        waiting = [i for i in knowledge.catalog(ws) if i.needs_review and i.kind in ("fact", "skill")]
        new = [i for i in waiting if i.trust == knowledge.UNREVIEWED]
        old = [i for i in waiting if i.trust != knowledge.UNREVIEWED and i.trust != knowledge.QUARANTINED]
        if new:
            found.append({"text": f"{len(new)} fact(s) or skill(s) your mishmish wrote wait for you to look at them.", "tab": "knowledge"})
        if old and any((ws.config.get(name) or {}).get("enabled") for name in ("telegram", "discord")):
            found.append({"text": f"{len(old)} project fact(s) or skill(s) aren't used in groups until you say others may read them.", "tab": "knowledge"})
        if discovery.offered(ws):
            found.append({"text": "Your mishmish can look around this project and propose notes about it.", "tab": "knowledge"})
    except Exception:  # a note must never stop the page from showing
        pass
    return found


def attention(ws: Workspace) -> list[dict]:
    """Things the terminal would have asked or warned about. Here they wait on the first page."""
    items: list[dict] = []
    add = lambda text, tab: items.append({"text": text, "tab": tab})  # noqa: E731
    active = active_brain(ws)
    if active is None:
        add("No brain can answer: all of them are blocked.", "brains")
    elif (active.kind == "anthropic" and not _anthropic_ready(ws)) or (active.kind == "openai" and not _openai_ready(ws)):
        add("Your mishmish has no brain yet. Choose one so it can think.", "brains")
    elif not brains.health(ws, active).ok and active.is_real:
        add(f"{active.label} can't answer: {brains.describe_health(active, brains.health(ws, active))}.", "brains")
    for program in brains.pending_consent(ws):
        add(f"{brains.LABELS[program]} is installed. May it be used as a backup?", "brains")
    queued = legume.queued(ws)
    if queued:
        held = sum(1 for item in queued if legume.held(ws, item))
        add(f"{len(queued)} request(s) are waiting for a real brain" + (f", {held} of them for your yes." if held else "."), "brains")
    try:
        better = legume.upgrade_offer(ws)
        if better:
            add(f"This computer can run a better legume model: {better.name} ({better.size:g} GB).", "brains")
    except Exception:
        pass
    waiting = [l for l in experience.own_lessons(ws) if experience.unreviewed(l)]
    if waiting:
        add(f"{len(waiting)} lesson(s) from chats or helpers are private until you check them.", "experience")
    from . import skill_growth

    ready = skill_growth.drafts(ws)
    if ready:
        add(f"{len(ready)} lesson(s) proved themselves and could become a skill.", "skills")
    items += _knowledge_waiting(ws)
    if owner.notice(ws):
        add("Some chat accounts were never reviewed. Say which ones are you.", "channels")
    for name in ws.pending_channel_import():
        add(f"{name} settings came with this project, and {name} is locked until you review them.", "settings")
    for ignored in ws.ignored_shared_settings():
        add(f"The project tried to set {ignored.split(' (')[0]}, which is ignored: only this computer may set it.", "settings")
    try:
        git = gitsetup.check(ws)
        if git.fixes:
            add("Git needs a small change to match how this mishmish travels.", "settings")
        if git.personal:
            add(f"Notes about you are in git, or about to be: {', '.join(git.personal)}.", "settings")
    except Exception:
        pass
    try:
        if updater.notice():
            add("A new version of mishmish is available.", "settings")
        if whatsnew.unseen():
            add("There's something new in mishmish.", "help")
    except Exception:  # a note must never stop the page from showing
        pass
    return items
