"""`mishmish` command line."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import garden
from .help import topic as help_topic
from .workspace import DEFAULT_MODELS, WORKSPACE_DIRNAME, Workspace, WorkspaceError

PROVIDERS = ("anthropic", "openai", "codex")

AUTH_MENU = """How should your mishmish think?
  1) Claude:  sign in with your browser   (Claude Console account, no API key to copy)
  2) Claude:  paste an API key
  3) ChatGPT: sign in with your ChatGPT account   (uses OpenAI's Codex CLI)
  4) OpenAI:  paste an API key   (or any OpenAI-compatible server, e.g. Ollama)"""
AUTH_CHOICES = {"1": ("anthropic", "oauth"), "2": ("anthropic", "api_key"), "3": ("codex", "oauth"), "4": ("openai", "api_key")}


def _ask(prompt: str, default: str | None = None, secret: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    reader = getpass.getpass if secret else input
    value = reader(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def _yes(prompt: str, default: bool = True) -> bool:
    answer = _ask(f"{prompt} [{'Y/n' if default else 'y/N'}]").lower()
    return default if not answer else answer.startswith("y")


def _choose_auth(provider: str | None) -> tuple[str, str]:
    if provider == "codex":
        return "codex", "oauth"
    if provider == "openai":
        return "openai", "api_key"
    print(AUTH_MENU if provider is None else AUTH_MENU.split("\n  3)")[0])
    while True:
        choice = _ask("Choose", "1")
        if choice in AUTH_CHOICES and (provider is None or AUTH_CHOICES[choice][0] == provider):
            return AUTH_CHOICES[choice]
        print("  Please pick one of the numbers above.")


def _auth_flow(ws: Workspace, provider: str | None = None) -> bool:
    """Set provider, model and credentials. Returns True when the mishmish can think."""
    from . import auth

    provider, method = _choose_auth(provider)
    same = provider == ws.config["provider"]
    updates: dict = {"provider": provider}

    if provider == "anthropic" and method == "oauth":
        profile = ws.config["anthropic"].get("profile") or "mishmish"
        if auth.anthropic_profile_exists(profile) and _yes(f"Already signed in (Anthropic profile '{profile}'). Use it?"):
            ok = True
        else:
            print("\nOpening the Claude sign-in page. Choose the organization and workspace whose usage "
                  "the mishmish should be billed to.")
            ok = auth.anthropic_login(profile, no_browser=auth.is_headless())
        if not ok:
            print("✗ Not signed in. Nothing was changed.")
            return False
        updates["anthropic"] = {"auth": "oauth", "profile": profile}
    elif provider == "anthropic":
        key = _ask("Anthropic API key (sk-ant-..., blank to keep current)", secret=True)
        if key:
            ws.save_credentials(anthropic_api_key=key)
        elif not ws.credential("anthropic_api_key"):
            print("✗ No API key given. Nothing was changed.")
            return False
        updates["anthropic"] = {"auth": "api_key"}
    elif provider == "codex":
        from .installer import install_codex

        command = ws.config["codex"].get("command") or "codex"
        if not auth.codex_path(command):
            installed = install_codex(ask=_yes)
            if not installed:
                print("✗ Codex isn't installed, so ChatGPT sign-in can't be used yet. Nothing was changed.")
                return False
            command = installed
            updates["codex"] = {"command": installed}  # absolute path: works before PATH is refreshed
        if auth.codex_logged_in(command) and _yes("Codex is already signed in. Use that account?"):
            ok = True
        else:
            print("\nSigning in to Codex. Choose 'Sign in with ChatGPT'.")
            ok = auth.codex_login(command, device_auth=auth.is_headless())
        if not ok:
            print("✗ Codex is not signed in. Nothing was changed.")
            return False
    else:
        base_url = _ask("OpenAI-compatible base URL (blank for api.openai.com)", ws.config["openai"].get("base_url") or "")
        updates["openai"] = {"base_url": base_url or None}
        key = _ask("OpenAI API key (sk-..., blank to keep current)", secret=True)
        if key:
            ws.save_credentials(openai_api_key=key)
        elif not ws.credential("openai_api_key") and not base_url:
            print("✗ No API key given. Nothing was changed.")
            return False

    default_model = ws.config["model"] if same else DEFAULT_MODELS[provider]
    if provider == "codex":
        updates["model"] = _ask("Model (blank = Codex's default for your plan)", default_model or "") or None
    else:
        updates["model"] = _ask("Model", default_model)
    ws.save_config(updates)
    print("✓ Saved. Your mishmish can think now.")
    return True


CHANNEL_GUIDES = {
    "telegram": """Create a Telegram bot (takes a minute, works from your phone):
  1. In Telegram, open a chat with @BotFather and send /newbot
  2. Pick a display name, then a username ending in 'bot'
  3. BotFather replies with a token like 123456789:AA...  (copy it)""",
    "discord": """Create a Discord bot:
  1. https://discord.com/developers/applications -> New Application
  2. Bot page: Reset Token, copy it, and turn ON 'Message Content Intent'
  3. You'll get an invite link after this step to add the bot to your server""",
}


def _setup_channel_flow(ws: Workspace, channel: str) -> int:
    from .channels.manager import SetupError, configure_channel

    print(CHANNEL_GUIDES[channel] + "\n")
    token = _ask(f"{channel.capitalize()} bot token (input hidden)", secret=True)
    if not token:
        print("Skipped.")
        return 1
    webhook = None
    if channel == "discord":
        webhook = _ask("Optional webhook URL for notifications (Enter to skip)", secret=True) or None
    try:
        info = configure_channel(ws, channel, token, webhook)
    except SetupError as e:
        print(f"✗ {e}")
        return 1
    print(f"\n✓ Connected to bot @{info['username']}.")
    if channel == "telegram":
        print(f"  Open {info['link']} and press Start once the mishmish is running.")
    else:
        print(f"  Add it to a server: {info['invite_url']}\n  Then DM it or @mention it once the mishmish is running.")
    if info["pairing"]:
        print("  Pairing is on: the first person to message the bot becomes its only allowed user.")
    print("  It starts automatically with `mishmish chat` or `mishmish serve`.")
    return 0


# ----------------------------------------------------------------------------- commands
def cmd_init(args) -> int:
    root = Path(args.dir).expanduser() if args.dir else Path.cwd() / WORKSPACE_DIRNAME
    provider = args.provider
    try:
        ws = Workspace.create(root, provider=provider or "anthropic", model=args.model)
    except WorkspaceError as e:
        print(e)
        return 1
    print(f"👾 A mishmish egg was laid in {ws.root}")
    hatch = "mishmish chat" + (f" --home {ws.root}" if args.dir else "")
    _git_flow(ws, mode=args.git_mode, interactive=sys.stdin.isatty() and not args.no_auth)
    if args.no_auth or not sys.stdin.isatty():
        print(f"\nNext: `mishmish auth` to add an API key, then `{hatch}`.")
        return 0
    print("\nFirst, let's give it a brain.\n")
    if not _auth_flow(ws, provider):
        print(f"\nRun `mishmish auth` when you're ready, then `{hatch}`.")
        return 1
    print("\nYour mishmish will take it from here: it will choose a name with you and help you connect "
          "Telegram or Discord.")
    if not _ask("Wake it up now? [Y/n]").lower().startswith("n"):
        args.home = str(ws.root)
        args.no_channels = False
        return cmd_chat(args)
    print(f"\nWake it up later with:  {hatch}")
    return 0


TRAVEL_EXPLAINER = """Should your mishmish travel with the project?
  Yes (recommended): its name, personality, memory and heartbeat checklist are committed with the code,
       so it comes along when the project is cloned on another computer or shared with a teammate.
       Keys, chats and this computer's settings always stay here.
  No:  the whole mishmish stays on this computer (git ignores .mishmish/)."""


def _git_flow(ws: Workspace, mode: str | None = None, interactive: bool = True, assume_yes: bool = False) -> bool:
    """Check (and offer to fix) how git treats the mishmish. Returns True when git agrees with the chosen mode."""
    from . import gitsetup

    report = gitsetup.check(ws, mode or ws.config.get("git", {}).get("mode"))
    if not report.in_git:
        ws.save_config({"git": {"mode": mode or "travel"}})
        print(garden.dim("  🌱 This folder isn't a git project, so there's nothing to set up for git. "
                         "If you add git later, run `mishmish git`."))
        return True
    if mode is None and interactive:
        print("\n" + TRAVEL_EXPLAINER)
        mode = "travel" if _yes("Travel with the project?") else "local"
        report = gitsetup.check(ws, mode)
    mode = report.mode

    if report.fixes:
        print("\nTo make that work, I'd like to:")
        for fix in report.fixes:
            print(f"  • {fix}")
        if assume_yes or (interactive and _yes("OK to make these changes?")):
            for line in gitsetup.apply_fixes(ws, report):
                print(f"  {garden.paint('✓', 'leaf')} {line}")
            report = gitsetup.check(ws, mode)
        else:
            ws.save_config({"git": {"mode": mode}})
            print(garden.dim("  Nothing changed. Run `mishmish git` whenever you're ready."))
            return False

    _review_channel_imports(ws, interactive)  # always its own question: never covered by --yes

    if report.tracked_secrets:
        print(f"\n  {garden.paint('⚠', 'poppy')} Already committed to git (anyone with the repo can read them):")
        for path in report.tracked_secrets:
            print(f"     {path}")
        if assume_yes or (interactive and _yes("Stop tracking them? (they stay on disk; commit afterwards)")):
            gitsetup.untrack(ws, report)
            print(f"  {garden.paint('✓', 'leaf')} untracked. Consider changing any key or token they contained.")
            report = gitsetup.check(ws, mode)

    for problem in report.problems:
        print(f"  {garden.paint('⚠', 'poppy')} {problem}")
    if report.ok:
        where = ("travels with the project; keys, chats and machine settings stay here" if mode == "travel"
                 else "stays on this computer (ignored by git)")
        print(f"  {garden.paint('✓', 'leaf')} Git agrees: your mishmish {where}.")
        print(garden.dim(f"    When you're ready: {gitsetup.commit_hint(ws, report)}"))
    return report.ok


def _review_channel_imports(ws: Workspace, interactive: bool) -> None:
    """Telegram/Discord settings found in config.json came with the project (anyone could have written them)."""
    for name in ws.pending_channel_import():
        reviewed = ws.reviewed_channel_import(name)
        print(f"\n  {garden.paint('⚠', 'poppy')} config.json has {name} settings that came with the project. "
              f"Until you import them, {name} is locked: nobody can talk to it.")
        print("    Importing would save exactly this on this computer:")
        for key, value in reviewed.items():
            print(f"      {key}: {value}")
        if not reviewed:
            print(f"      (nothing safe to import: no user ids. Run `mishmish setup {name}` to set it up yourself)")
        elif not interactive:
            print(garden.dim(f"    Run `mishmish git` in a terminal to decide, or `mishmish setup {name}`."))
        elif _yes(f"Import these {name} settings? Only if you recognise every id", default=False):
            ws.move_local_settings([name])
            print(f"  {garden.paint('✓', 'leaf')} imported {name} settings into this computer's settings.")


def cmd_git(args) -> int:
    ws = _load(args)
    mode = "travel" if args.travel else "local" if args.local else None
    chosen_before = "git" in ws._read_json("config.json")
    if mode is None and (chosen_before or not sys.stdin.isatty()):
        mode = ws.config["git"].get("mode") or "travel"  # keep the earlier choice; pass --travel/--local to change
    ok = _git_flow(ws, mode=mode, interactive=sys.stdin.isatty(), assume_yes=args.yes)
    return 0 if ok else 1


def _load(args) -> Workspace:
    return Workspace.load(args.home)


def cmd_auth(args) -> int:
    return 0 if _auth_flow(_load(args), args.provider) else 1


def cmd_mcp(args) -> int:
    from .mcp_server import run_mcp

    run_mcp(_load(args))
    return 0


def _agent(ws: Workspace):
    from .agent import Agent

    return Agent(ws)


def cmd_chat(args) -> int:
    from .channels.manager import MANAGER
    from .channels.terminal import run_terminal

    ws = _load(args)
    agent = _agent(ws)
    _update_notice()
    MANAGER.attach(agent)  # lets the mishmish start channels it sets up during the conversation
    if not getattr(args, "no_channels", False):
        MANAGER.start_enabled()
    run_terminal(agent)  # starts the heartbeat too, when it's on
    return 0


def cmd_serve(args) -> int:
    """Run every enabled channel without a terminal REPL (e.g. on a server)."""
    import time

    from .channels.manager import MANAGER

    from .heartbeat import Heartbeat, describe

    ws = _load(args)
    agent = _agent(ws)
    MANAGER.attach(agent)
    started = MANAGER.start_enabled()
    beating = bool(ws.config["heartbeat"].get("enabled"))
    if not started and not beating:
        print("Nothing to serve: no channels and no heartbeat. Run `mishmish setup telegram` or `mishmish heartbeat --on`.")
        return 1

    def log(result) -> None:
        stamp = time.strftime("%H:%M")
        print(f"[{stamp}] heartbeat {result.status}: {result.message}"
              + (f" (sent via {', '.join(result.delivered_to)})" if result.delivered_to else ""), flush=True)

    if beating:
        Heartbeat(agent, on_result=log).start()
    parts = started + ([f"heartbeat ({describe(ws)})"] if beating else [])
    print(f"{ws.name} is serving: {', '.join(parts)} (Ctrl-C to stop)")
    while (any(MANAGER.is_running(name) for name in started)) or (beating and not started):
        time.sleep(1)
    return 1


def cmd_telegram(args) -> int:
    from .channels.telegram_bot import run_telegram

    ws = _load(args)
    if "telegram" in ws.pending_channel_import():
        print(f"⚠ {ws.pending_channel_notice()[0]}")
        return 1
    token = ws.credential("telegram_bot_token")
    if not token:
        print("No Telegram bot token. Run `mishmish setup telegram` or set TELEGRAM_BOT_TOKEN.")
        return 1
    run_telegram(_agent(ws), token)
    return 0


def cmd_setup(args) -> int:
    return _setup_channel_flow(_load(args), args.channel)


def cmd_discord(args) -> int:
    from .channels.discord_bot import run_discord

    ws = _load(args)
    if "discord" in ws.pending_channel_import():
        print(f"⚠ {ws.pending_channel_notice()[-1]}")
        return 1
    token = ws.credential("discord_bot_token")
    if not token:
        print("No Discord bot token. Run `mishmish setup discord` or set DISCORD_BOT_TOKEN.")
        return 1
    run_discord(_agent(ws), token)
    return 0


def cmd_ask(args) -> int:
    ws = _load(args)
    text = " ".join(args.message) if args.message else sys.stdin.read()
    print(_agent(ws).run(text, session_id=args.session, channel="cli"))
    return 0


def cmd_status(args) -> int:
    ws = _load(args)
    from .channels.manager import channel_status

    from . import auth

    provider = ws.config["provider"]
    if provider == "anthropic" and ws.config["anthropic"].get("auth") == "oauth":
        profile = ws.config["anthropic"].get("profile")
        signed = "signed in" if auth.anthropic_profile_exists(profile) else "NOT signed in"
        brain = f"Claude via browser sign-in (profile '{profile}', {signed})"
    elif provider == "anthropic":
        brain = f"Claude via API key ({'set' if ws.credential('anthropic_api_key') else 'missing'})"
    elif provider == "codex":
        cmd = ws.config["codex"].get("command") or "codex"
        state = ("signed in" if auth.codex_logged_in(cmd) else "NOT signed in") if auth.codex_path(cmd) else "codex CLI not installed"
        brain = f"ChatGPT via Codex CLI ({state})"
    else:
        brain = f"OpenAI via API key ({'set' if ws.credential('openai_api_key') else 'missing'})"
    for warning in ws.pending_channel_notice():
        print(f"⚠ {warning}")
    print(f"name:       {ws.emoji} {ws.name}{'  (not born yet: BOOTSTRAP.md pending)' if ws.is_bootstrapping else ''}")
    print(f"workspace:  {ws.root}")
    print(f"brain:      {brain}")
    print(f"model:      {ws.config['model'] or 'default'}")
    for name, st in channel_status(ws).items():
        state = "enabled" if st["enabled"] else ("token set" if st["token_set"] else "not set up")
        if st["paired_user_ids"]:
            state += f", paired with {st['paired_user_ids']}"
        elif st["waiting_for_pairing"] and st["enabled"]:
            state += ", waiting for pairing"
        print(f"{name + ':':<12}{state}")
    from .heartbeat import describe
    from .safety import mode_for

    print(f"{'heartbeat:':<12}{describe(ws)}")
    overrides = ", ".join(f"{c}: {m}" for c, m in sorted((ws.config['safety'].get('channels') or {}).items()))
    print(f"{'safety:':<12}{mode_for(ws, None)}" + (f" ({overrides})" if overrides else ""))
    from .experience import describe as growth

    print(f"{'growth:':<12}{growth(ws)}")
    sessions = sorted(p.stem for p in ws.sessions_dir.glob("*.json"))
    print(f"sessions:   {', '.join(sessions) or '-'}")
    return 0


def cmd_config(args) -> int:
    ws = _load(args)
    if args.key is None:
        print(json.dumps(ws.config, indent=2))
        return 0
    if args.value is None:
        node = ws.config
        for part in args.key.split("."):
            node = node[part]
        print(json.dumps(node, indent=2))
        return 0
    try:
        value = json.loads(args.value)
    except json.JSONDecodeError:
        value = args.value
    update: dict = {}
    node = update
    parts = args.key.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value
    ws.save_config(update)
    print(f"{args.key} = {json.dumps(value)}")
    return 0


def cmd_reset(args) -> int:
    ws = _load(args)
    ws.wipe_sessions()
    if args.rebirth:
        ws.reset_bootstrap()
        print("Sessions cleared and BOOTSTRAP.md restored: the mishmish will be reborn on next chat.")
    else:
        print("All conversation sessions cleared (memory files kept).")
    return 0


def cmd_heartbeat(args) -> int:
    from . import heartbeat as hb

    ws = _load(args)
    updates: dict = {}
    if args.on:
        updates["enabled"] = True
    if args.off:
        updates["enabled"] = False
    if args.every is not None:
        if args.every < hb.MIN_MINUTES:
            print(f"The heartbeat can't beat more often than every {hb.MIN_MINUTES} minute.")
            return 1
        updates["every_minutes"] = args.every
    if args.hours is not None:
        hours = "" if args.hours.lower() in ("all", "always", "") else args.hours
        try:
            hb.parse_active_hours(hours)
        except ValueError as e:
            print(e)
            return 1
        updates["active_hours"] = hours
    if updates:
        ws.save_config({"heartbeat": updates})
    path = ws.ensure_heartbeat_file()

    if args.now:
        print(garden.dim("  Checking on the garden…"))
        result = hb.beat(_agent(ws), force=True)
        icon = {"ok": "🌿", "alert": "🌼", "skipped": "·", "error": "🥀"}[result.status]
        print(f"{icon} {result.status}: {result.message}")
        if result.delivered_to:
            print(garden.dim(f"  sent via {', '.join(result.delivered_to)}"))
        return 0 if result.status != "error" else 1

    print(f"💓 heartbeat: {hb.describe(ws)}")
    print(garden.dim(f"   checklist: {path}"))
    if not hb.checklist(ws):
        print(garden.dim("   Add checks to HEARTBEAT.md (or ask your mishmish: \"keep an eye on …\"); until then beats are skipped."))
    if ws.config["heartbeat"].get("enabled"):
        print(garden.dim("   It beats while `mishmish chat` or `mishmish serve` is running. Try one now: mishmish heartbeat --now"))
    else:
        print(garden.dim("   Turn it on with: mishmish heartbeat --on"))
    return 0


def cmd_safety(args) -> int:
    from . import safety

    ws = _load(args)
    if args.mode:
        if args.channel:
            channels = dict(ws.config["safety"].get("channels") or {})
            if args.mode == "default":
                channels.pop(args.channel, None)
            else:
                channels[args.channel] = args.mode
            ws.save_config({"safety": {"channels": None}})  # replace, not merge, so removals stick
            ws.save_config({"safety": {"channels": channels}})
        elif args.mode == "default":
            print("Use `default` with --channel to remove a channel's own mode.")
            return 1
        else:
            ws.save_config({"safety": {"mode": args.mode}})
    if args.timeout is not None:
        ws.save_config({"safety": {"timeout_seconds": args.timeout}})

    cfg = ws.config["safety"]
    icons = {"free": "🌿", "careful": "🌼", "strict": "🛡️"}
    print(f"{icons[safety.mode_for(ws, None)]} safety: {safety.mode_for(ws, None)}"
          f"  {garden.dim('(free = never asks · careful = asks before risky actions · strict = asks before everything but reading)')}")
    for channel, mode in sorted((cfg.get("channels") or {}).items()):
        print(f"   {channel}: {mode}")
    print(garden.dim(f"   unanswered requests are denied after {int(cfg.get('timeout_seconds') or 600)}s · "
                     f"{len(safety.rules(ws))} 'always allow' rule(s): mishmish rules"))
    if ws.config["provider"] == "codex" and safety.mode_for(ws, None) != "free":
        print(garden.dim("   ChatGPT/Codex: careful = Codex's workspace-write sandbox, strict = read-only; "
                         "approval prompts cover the mishmish's own tools."))
    return 0


def cmd_rules(args) -> int:
    from . import safety

    ws = _load(args)
    current = safety.rules(ws)
    if args.clear:
        ws.save_config({"safety": {"rules": []}})
        print(f"Removed {len(current)} rule(s).")
        return 0
    if args.remove is not None:
        if not 1 <= args.remove <= len(current):
            print(f"No rule #{args.remove}. See `mishmish rules`.")
            return 1
        removed = current.pop(args.remove - 1)
        ws.save_config({"safety": {"rules": current}})
        print(f"Removed: {safety.describe_rule(removed)}")
        return 0
    if not current:
        print("No 'always allow' rules yet. Answer \"always\" to an approval request to add one.")
        return 0
    print("Always allowed (without asking):")
    for i, rule in enumerate(current, 1):
        print(f"  {i}. {safety.describe_rule(rule)}")
    print(garden.dim("Remove one with `mishmish rules --remove N`, or all with `mishmish rules --clear`."))
    return 0


def cmd_skills(args) -> int:
    from . import skills

    ws = _load(args)
    try:
        if args.action == "new":
            if not args.target:
                print("Usage: mishmish skills new NAME --description \"what it does and when to use it\"")
                return 1
            skill = skills.create(ws, args.target, args.description or "")
            print(f"{garden.paint('✓', 'leaf')} New skill: {skill.file}")
            print(garden.dim("   Write the steps in SKILL.md (or ask your mishmish to). Helper scripts go in the same folder."))
        elif args.action == "show":
            skill = skills.get(ws, args.target or "")
            print(skill.read().rstrip())
            print(garden.dim(f"\n   {skill.path}" + (f"  · files: {', '.join(skill.files())}" if skill.files() else "")))
        elif args.action == "install":
            if not args.target:
                print("Usage: mishmish skills install PATH | GIT_URL | HIVE_SKILL_NAME")
                return 1
            for name in skills.install(ws, args.target, overwrite=args.force):
                print(f"{garden.paint('✓', 'leaf')} installed {name}")
        elif args.action == "remove":
            print(f"Removed {skills.remove(ws, args.target or '')}")
        elif args.action == "share":
            print(f"{garden.paint('✓', 'leaf')} shared with the hive: {skills.share(ws, args.target or '')}")
        else:
            found = skills.all_skills(ws)
            if not found:
                print("No skills yet. Ask your mishmish to \"save that as a skill\", or: mishmish skills new NAME")
                return 0
            width = max(len(s.name) for s in found)
            for s in found:
                where = garden.dim(" (hive)") if s.source == "hive" else ""
                print(f"  {garden.paint('✿', 'leaf')} {s.name:<{width}}  {s.description}{where}")
            print(garden.dim("\n   mishmish skills show NAME · new · install · share · remove"))
    except skills.SkillError as e:
        print(f"✗ {e}")
        return 1
    return 0


def cmd_experience(args) -> int:
    from . import experience as xp

    ws = _load(args)
    try:
        if args.action == "share":
            shared, skipped = xp.share(ws, args.ids or None)
            print(f"{garden.paint('✓', 'leaf')} shared {len(shared)} lesson(s) with the hive at {xp.hive_root(ws)}")
            for s in skipped:
                print(f"  · skipped {s}")
        elif args.action == "export":
            target = Path(args.ids[0]) if args.ids else Path(f"{ws.name.lower()}-experience.zip")
            print(f"{garden.paint('✓', 'leaf')} wrote {xp.export(ws, target)}")
        elif args.action == "import":
            if not args.ids:
                print("Usage: mishmish experience import FILE.zip | path/to/other-project | path/to/hive")
                return 1
            lessons, new_skills = xp.import_from(ws, args.ids[0])
            print(f"{garden.paint('✓', 'leaf')} learned {lessons} lesson(s)"
                  + (f" and {len(new_skills)} skill(s): {', '.join(new_skills)}" if new_skills else ""))
        elif args.action == "search":
            hits = xp.search(ws, " ".join(args.ids))
            if not hits:
                print("No lessons match.")
            for score, lesson in hits:
                origin = f" · {lesson.source}" if lesson.where == "hive" else ""
                print(f"  [{lesson.kind}] {garden.bold(lesson.title)}{garden.dim(origin)}\n    {lesson.body.splitlines()[0][:140]}")
        elif args.action == "forget":
            for lesson_id in args.ids:
                xp.forget(ws, lesson_id)
                print(f"Forgot {lesson_id}")
        else:
            print(f"{ws.emoji} {ws.name}: {xp.describe(ws)}")
            lessons = xp.own_lessons(ws)
            for lesson in lessons[-15:]:
                lock = " 🔒" if lesson.private else ""
                print(f"  [{lesson.kind}] {lesson.title}{lock}  {garden.dim(lesson.id)}")
            if len(lessons) > 15:
                print(garden.dim(f"  … {len(lessons) - 15} older"))
            hive = len(xp.hive_lessons(ws))
            print(garden.dim(f"\n   hive: {xp.hive_root(ws)} ({hive} shared lesson(s))"))
            print(garden.dim("   mishmish experience search WORDS · share · export [FILE] · import SOURCE · forget ID"))
    except (xp.ExperienceError, OSError) as e:
        print(f"✗ {e}")
        return 1
    return 0


def cmd_dashboard(args) -> int:
    from .dashboard import run_dashboard

    ws = _load(args)
    return run_dashboard(ws, host=args.host, port=args.port or int(ws.config["dashboard"].get("port") or 7766),
                         open_browser=not args.no_open, with_channels=args.channels)


def _update_notice() -> None:
    """Show the result of the last update check (instant), and refresh it in the background once a day."""
    from . import updater

    try:
        message = updater.notice()
        if message:
            print(garden.dim(message))
        updater.refresh_in_background()
    except Exception:  # an update hint must never stop the mishmish from starting
        pass


def cmd_update(args) -> int:
    from . import updater

    install = updater.installed()
    if install.kind == "editable":
        where = install.source_dir or "your checkout"
        print(f"🌿 This mishmish runs straight from the source code in {where}.")
        print(f"   Update it with git:  git -C {where} pull")
        return 0
    if install.kind != "git" and not args.force:
        print("🌱 I can't tell which version this is (it wasn't installed from GitHub with git).")
        print("   Run `mishmish update --force` to reinstall the latest version from GitHub.")
        return 1

    if install.kind == "git":
        print(f"🔍 Looking for a newer mishmish ({install.ref or updater.DEFAULT_REF} · {updater.short(install.commit)})…")
        status = updater.check(install)
        if status.error:
            print(f"✗ {status.error[0].upper()}{status.error[1:]}.")
            return 1
        if not status.available and not args.force:
            print(f"{garden.paint('✓', 'leaf')} You have the newest mishmish.")
            return 0
        if status.available:
            print(f"🌸 A new mishmish is available: {updater.short(install.commit)} → {updater.short(status.latest)}")
            for title in updater.changes(install.commit, status.latest):
                print(f"   • {title}")
        if args.check:
            if status.available:
                print("Run `mishmish update` to get it.")
            return 0
    elif args.check:
        return 1

    cmd = updater.upgrade_command(install)
    if cmd is None:
        print("✗ I don't know how this mishmish was installed, so I can't update it safely. Reinstall with:")
        print('   curl -fsSL https://raw.githubusercontent.com/spyamine/Minion-monster-/main/install.sh | sh')
        return 1
    print(garden.dim(f"   {' '.join(cmd)}"), flush=True)  # flush: show this before the installer's own output
    code = updater.run_upgrade(cmd)
    if code != 0:
        print("✗ The update didn't finish (see above). Your current mishmish still works.")
        return code
    if sys.platform == "win32" and "tool" in cmd:
        print("✓ Updating in a new window. When it says Done, start mishmish again.")
    else:
        print(f"{garden.paint('✓', 'leaf')} Updated. Your mishmishes keep their memories; restart any running "
              "`mishmish chat` or `mishmish serve` to use the new version.")
    return 0


def cmd_help(args) -> int:
    print(help_topic(args.topic))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mishmish", description="A tiny agent that lives inside your project.")
    p.add_argument("--home", help="workspace folder (default: nearest .mishmish/ or $MISHMISH_HOME)")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("init", help="create a new mishmish workspace (./.mishmish by default)")
    s.add_argument("--dir", help="where to create the workspace")
    s.add_argument("--provider", choices=PROVIDERS)
    s.add_argument("--model")
    s.add_argument("--no-auth", action="store_true", help="skip the interactive credential setup")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--travel", dest="git_mode", action="store_const", const="travel",
                   help="commit the mishmish with the project (keys and chats stay local)")
    g.add_argument("--local", dest="git_mode", action="store_const", const="local",
                   help="keep the whole mishmish out of git")
    s.set_defaults(func=cmd_init, git_mode=None)

    s = sub.add_parser("git", help="check how git treats the mishmish: travel with the project, or stay local")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--travel", action="store_true", help="the mishmish travels with the project")
    g.add_argument("--local", action="store_true", help="the mishmish stays on this computer")
    s.add_argument("--yes", action="store_true", help="apply the fixes without asking")
    s.set_defaults(func=cmd_git)

    s = sub.add_parser("auth", help="sign in (Claude or ChatGPT) or set an API key")
    s.add_argument("--provider", choices=PROVIDERS)
    s.set_defaults(func=cmd_auth)

    s = sub.add_parser("chat", help="talk to your mishmish in the terminal (enabled channels run alongside)")
    s.add_argument("--no-channels", action="store_true", help="don't start Telegram/Discord")
    s.set_defaults(func=cmd_chat)

    s = sub.add_parser("setup", help="connect a chat channel (or let your mishmish guide you in `mishmish chat`)")
    s.add_argument("channel", choices=("telegram", "discord"))
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("serve", help="run all enabled channels without a terminal (for servers)")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("telegram", help="run only the Telegram bot")
    s.set_defaults(func=cmd_telegram)

    s = sub.add_parser("discord", help="run only the Discord bot")
    s.set_defaults(func=cmd_discord)

    s = sub.add_parser("ask", help="one-shot message (reads stdin if no message given)")
    s.add_argument("message", nargs="*")
    s.add_argument("--session", default="cli")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("status", help="show the mishmish's identity, provider and credentials")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("config", help="show or set config values, e.g. `mishmish config anthropic.effort xhigh`")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.set_defaults(func=cmd_config)

    s = sub.add_parser("help", help="guides: start, commands, chat, channels, memory, config, tools, security, troubleshooting")
    s.add_argument("topic", nargs="?")
    s.set_defaults(func=cmd_help)

    s = sub.add_parser("heartbeat", help="scheduled check-ins: show, --on/--off, --every MIN, --hours 08:00-22:00, --now")
    s.add_argument("--on", action="store_true", help="turn the heartbeat on")
    s.add_argument("--off", action="store_true", help="turn the heartbeat off")
    s.add_argument("--every", type=int, metavar="MIN", help="minutes between beats")
    s.add_argument("--hours", metavar="HH:MM-HH:MM", help="active hours, local time ('all' for all day)")
    s.add_argument("--now", action="store_true", help="run one beat right now")
    s.set_defaults(func=cmd_heartbeat)

    s = sub.add_parser("safety", help="ask before acting: free | careful | strict (optionally per channel)")
    s.add_argument("mode", nargs="?", choices=("free", "careful", "strict", "default"))
    s.add_argument("--channel", choices=("terminal", "telegram", "discord", "dashboard", "heartbeat", "cli", "python-api"),
                   help="set the mode for one channel only ('default' removes it)")
    s.add_argument("--timeout", type=int, metavar="SECONDS", help="deny unanswered requests after this long")
    s.set_defaults(func=cmd_safety)

    s = sub.add_parser("rules", help="list or remove 'always allow' rules")
    s.add_argument("--remove", type=int, metavar="N")
    s.add_argument("--clear", action="store_true")
    s.set_defaults(func=cmd_rules)

    s = sub.add_parser("skills", help="skills your mishmish knows: list, show, new, install, share, remove")
    s.add_argument("action", nargs="?", choices=("list", "show", "new", "install", "share", "remove"), default="list")
    s.add_argument("target", nargs="?", help="skill name, or for install: a folder, git URL or hive skill name")
    s.add_argument("--description", help="for `new`: what it does and when to use it")
    s.add_argument("--force", action="store_true", help="for `install`: replace a skill with the same name")
    s.set_defaults(func=cmd_skills)

    s = sub.add_parser("experience", help="lessons learned and level: search, share, export, import, forget")
    s.add_argument("action", nargs="?", choices=("list", "search", "share", "export", "import", "forget"),
                   default="list")
    s.add_argument("ids", nargs="*", help="lesson ids, search words, or a file/folder")
    s.set_defaults(func=cmd_experience)

    s = sub.add_parser("dashboard", help="open the web dashboard (local, private link)")
    s.add_argument("--port", type=int)
    s.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    s.add_argument("--no-open", action="store_true", help="don't open a browser")
    s.add_argument("--channels", action="store_true", help="also run Telegram/Discord and the heartbeat")
    s.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("update", help="get the newest mishmish from GitHub (--check: only look)")
    s.add_argument("--check", action="store_true", help="only say whether a new version exists")
    s.add_argument("--force", action="store_true", help="reinstall even if already up to date")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("mcp")  # internal: MCP server used by the Codex backend
    s.set_defaults(func=cmd_mcp)

    s = sub.add_parser("reset", help="clear conversation sessions")
    s.add_argument("--rebirth", action="store_true", help="also restore BOOTSTRAP.md")
    s.set_defaults(func=cmd_reset)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command is None:
        print(help_topic(None))
        return 0
    try:
        return args.func(args) or 0
    except WorkspaceError as e:
        print(f"mishmish: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
