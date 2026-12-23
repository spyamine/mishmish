"""`mishmish` command line."""

from __future__ import annotations

import argparse
import builtins
import getpass
import json
import sys
import time
from dataclasses import replace
from typing import Callable
from pathlib import Path

from . import aliases, garden
from .help import topic as help_topic
from .workspace import DEFAULT_MODELS, WORKSPACE_DIRNAME, Workspace, WorkspaceError

PROVIDERS = ("anthropic", "openai", "codex", "claude_code")

AUTH_MENU = """How should your mishmish think?
  1) Claude:  sign in with your browser   (Claude Console account, no API key to copy)
  2) Claude:  paste an API key
  3) ChatGPT: sign in with your ChatGPT account   (uses OpenAI's Codex CLI)
  4) OpenAI:  paste an API key   (or any OpenAI-compatible server, e.g. Ollama)
  5) Claude:  your Claude subscription   (uses Anthropic's Claude Code CLI)"""
AUTH_CHOICES = {"1": ("anthropic", "oauth"), "2": ("anthropic", "api_key"), "3": ("codex", "oauth"), "4": ("openai", "api_key"),
                "5": ("claude_code", "oauth")}


def print(*values, **kwargs) -> None:  # noqa: A001
    """Every hint here names the command you typed: "run `naima update`" when you started mishmish as naima."""
    builtins.print(*(aliases.as_typed(v) if isinstance(v, str) else v for v in values), **kwargs)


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
    if provider == "claude_code":
        return "claude_code", "oauth"
    print(AUTH_MENU if provider is None else AUTH_MENU.split("\n  3)")[0])
    while True:
        choice = _ask("Choose", "1")
        if choice in AUTH_CHOICES and (provider is None or AUTH_CHOICES[choice][0] == provider):
            return AUTH_CHOICES[choice]
        print("  Please pick one of the numbers above.")


def _auth_flow(ws: Workspace, provider: str | None = None) -> bool:
    """Set provider, model and credentials. Returns True when the mishmish can think."""
    from . import accounts, auth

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
        env = accounts.current_env(ws, "codex")
        if auth.codex_logged_in(command, env) and _yes("Codex is already signed in. Use that account?"):
            ok = True
        else:
            print("\nSigning in to Codex. Choose 'Sign in with ChatGPT'.")
            ok = auth.codex_login(command, device_auth=auth.is_headless(), env=env)
        if not ok:
            print("✗ Codex is not signed in. Nothing was changed.")
            return False
    elif provider == "claude_code":
        from .brains import claude_command

        command = claude_command(ws)
        env = accounts.current_env(ws, "claude_code")
        if not auth.claude_logged_in(command, env):
            print("\nSigning in to Claude Code.")
            if not auth.claude_login(command, env):
                print("✗ Claude Code is not signed in. Nothing was changed.")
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
    if provider in ("codex", "claude_code"):
        name = "Codex" if provider == "codex" else "Claude Code"
        updates["model"] = _ask(f"Model (blank = {name}'s default for your plan)", default_model or "") or None
    else:
        updates["model"] = _ask("Model", default_model)
    ws.save_config(updates)
    print("✓ Saved. Your mishmish can think now.")
    _warn_if_not_first(ws, provider)
    _offer_second_account(ws)
    print(garden.dim("  So it never goes dead: `mishmish brain` shows its other brains, and `mishmish brain add legume` "
                     "sets up a small local one."))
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


def _warn_if_not_first(ws: Workspace, provider: str) -> None:
    """You signed in to one brain, but an earlier `mishmish brain use` or order can keep another one first."""
    from . import brains

    chain = brains.resolve_chain(ws)
    if chain and chain[0].name != provider:
        print(f"  Note: {chain[0].label} is still used first. To use {brains.LABELS.get(provider, provider)} instead: "
              f"mishmish brain use {provider}")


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
        print("  Pairing is on: when it starts, a one-time pairing code is printed in this terminal.\n"
              "  Send that code to the bot in a private message to become its only allowed user (it expires in 10 minutes).")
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
    if sys.stdin.isatty() and not args.no_auth:
        from . import gitsetup, permissions

        in_git = gitsetup.git_root(ws.project_root) is not None
        if in_git and _ask(
            f"Trust {ws.project_root} for local development? This allows edits, tests, builds and commits. [y/N]"
        ).lower() in ("y", "yes"):
            permissions.set_profile(ws, "developer")
            print("Developer permissions enabled. Switch any time with /permissions.")
        elif in_git:
            permissions.set_profile(ws, "assistant")
            print("Assistant permissions enabled. Project files are read-only.")
        else:
            _choose_safety(ws)
        _offer_project_alias(ws)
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


SAFETY_MENU = """\
How much may your mishmish do without asking you first?
  1) careful: asks before risky actions (shell commands, changing files, deleting). Recommended.
  2) strict:  asks before everything except reading.
  3) free:    never asks in the terminal, with your permissions: only for a project you trust.
              Telegram, Discord and heartbeats stay careful."""


def _choose_safety(ws: Workspace) -> None:
    """Asked once, when the project is made. Careful is the default; free only ever comes from a deliberate 3."""
    print("\n" + SAFETY_MENU)
    while True:
        choice = _ask("Choose", "1").lower()
        mode = {"1": "careful", "careful": "careful", "2": "strict", "strict": "strict", "3": "free", "free": "free"}.get(choice)
        if mode:
            break
        print("Type 1, 2 or 3.")
    if mode == "free":  # for the terminal only: a chat account shouldn't get a free hand because you do
        ws.save_config({"safety": {"mode": "careful", "channels": {"terminal": "free"}}})
    else:
        ws.save_config({"safety": {"mode": mode}})
    print(f"  {garden.paint('✓', 'leaf')} Safety: {mode}. Change it any time with `mishmish safety careful|strict|free`.")


def _offer_project_alias(ws: Workspace) -> None:
    """Asked once, when the project is made: a name that opens it from any folder. Only ever made because you said yes."""
    try:
        name = aliases.suggestion(ws.project_root)
        if name is None:
            return
        print(f"\nType `{name} chat` (or `{name} dashboard`…) from any folder to reach this project's mishmish.")
        if _yes(f"Add the command `{name}`?", default=False):
            aliases.add(name, ws.root)
            print(f"  {garden.paint('✓', 'leaf')} `{name}` opens this project from anywhere. Open a new terminal to use it.")
        else:
            print(garden.dim("  Later, with any name you like: mishmish alias add NAME --project"))
    except aliases.AliasError as e:
        print(garden.dim(f"  (No project command: {e})"))


def cmd_alias(args) -> int:
    try:
        if args.action == "list":
            _print_aliases()
            return 0
        if args.action == "remove":
            if args.all:
                removed = aliases.remove_all()
                print(f"{garden.paint('✓', 'leaf')} Removed: {', '.join(removed)}" if removed else "There are no aliases to remove.")
                return 0
            if not args.name:
                print("Which one? `mishmish alias remove NAME` (or --all).")
                return 1
            print(f"{garden.paint('✓', 'leaf')} `{aliases.remove(args.name)}` is gone.")
            return 0
        if not args.name:
            print("Choose a name: `mishmish alias add mm` (another name for mishmish), or "
                  "`mishmish alias add NAME --project` (opens this project from anywhere).")
            return 1
        project = None
        if args.project is not None:
            if args.project:
                from . import projects

                project = projects.find_in(Path(args.project))
                if project is None:
                    print(f"✗ There's no mishmish in {args.project}.")
                    return 1
            else:
                project = _load(args).root  # the project you're in (or the one --home, or a project alias, names)
        made = aliases.add(args.name, project)
    except aliases.AliasError as e:
        print(f"✗ {e}")
        return 1
    where = f"opens the project in {Path(made['project']).parent} from any folder" if made["project"] else \
        "is another name for mishmish: it finds the project from the folder you're in"
    print(f"{garden.paint('✓', 'leaf')} `{made['name']}` {where}.")
    print(garden.dim(f"   Try `{made['name']} status`. A terminal that was already open may need restarting first."))
    return 0


def cmd_voice(args) -> int:
    """Voice is set up once per computer, so this works in any folder. A project, if there is one, lends its OpenAI key."""
    from . import voice

    try:
        ws = _load(args)
    except WorkspaceError:
        ws = None
    say = lambda line: print(garden.dim(line), file=sys.stderr)  # noqa: E731  (stdout carries only the text, for scripts)
    try:
        if args.action in voice.SETTING_WORDS:
            print(voice.change(args.action, " ".join(args.value), ws))
        elif args.action == "setup":
            p = voice.prepare(say, ws)
            print(f"{garden.paint('✓', 'leaf')} Voice is ready: " + voice.status_lines(ws)[0])
            if p.engine == "local":
                print(garden.dim("   Send a voice message on Telegram or Discord, or type /voice in `mishmish chat`."))
        elif args.action == "transcribe":
            if not args.value:
                print("Which file? `mishmish voice transcribe FILE…`")
                return 1
            for name in args.value:
                heard = voice.transcribe(name, ws, say=say)
                print(heard.text if len(args.value) == 1 else f"{name}: {heard.text}")
        elif args.action == "listen":
            from .channels.terminal import listen

            heard = listen(ws, None, read=lambda: input(), say=lambda line: print(line, file=sys.stderr))
            if not heard:
                return 1
            print(heard)
        else:
            for line in voice.status_lines(ws):
                print(f"  {line}")
            print(garden.dim("\n   mishmish voice setup · transcribe FILE · listen · model NAME · language CODE · engine local|openai · "
                             "on · off · remove models|all"))
    except voice.VoiceError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


def _print_aliases() -> None:
    rows = aliases.listing()
    print(f"Built in: {', '.join(aliases.BUILT_IN)}  (the same program; it finds the project from the folder you're in)")
    if not rows:
        print(garden.dim("No other names yet. `mishmish alias add mm` makes one, `mishmish alias add NAME --project` "
                         "opens one project from anywhere."))
        return
    for row in rows:
        what = f"opens {row['folder']}" if row["project"] else "another name for mishmish"
        mark = garden.paint("✓", "leaf") if row["ok"] else garden.paint("⚠", "poppy")
        print(f"  {mark} {row['name']:<14} {what}" + (f"  ({row['problem']})" if row["problem"] else ""))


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
    if report.personal:
        print(f"  {garden.paint('⚠', 'poppy')} About you, and in git or about to be: {', '.join(report.personal)}. "
              "To keep it on this computer: mishmish privacy")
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
            _review_accounts(ws)


def _review_accounts(ws: Workspace) -> None:
    """Accounts that can already chat but were never said to be the owner's. Each one is its own question."""
    from . import owner

    for account in owner.unreviewed(ws):
        name = f"{account['channel']} account {account['id']}"
        print(f"\n{name} can chat with this mishmish. If it's you, its private chat can also use the shell, see your work "
              "and read your private files.")
        yes = _yes(f"Is {name} you?", default=False)
        print(f"  {garden.paint('✓', 'leaf')} {(owner.link if yes else owner.unlink)(ws, account['channel'], account['id'])}")


def cmd_owner(args) -> int:
    from . import owner

    ws = _load(args)
    if args.action in ("link", "unlink"):
        if not args.channel or not args.id:
            print(f"Use: mishmish owner {args.action} telegram|discord ID")
            return 1
        try:
            print((owner.link if args.action == "link" else owner.unlink)(ws, args.channel, args.id))
        except ValueError as e:
            print(f"  {garden.paint('✗', 'poppy')} {e}")
            return 1
        return 0
    if args.action is None and sys.stdin.isatty():
        _review_accounts(ws)
    print("You, at this computer, are the owner. Chat accounts that may talk to this mishmish:")
    for account in owner.accounts(ws):
        print(f"  {account['channel']} {account['id']} · {account['state']}")
    if not owner.accounts(ws):
        print("  none yet (mishmish setup telegram, or discord)")
    print(garden.dim("Change one: mishmish owner link|unlink telegram|discord ID"))
    return 0


def cmd_git(args) -> int:
    ws = _load(args)
    mode = "travel" if args.travel else "local" if args.local else None
    chosen_before = "git" in ws._read_json("config.json")
    if mode is None and (chosen_before or not sys.stdin.isatty()):
        mode = ws.config["git"].get("mode") or "travel"  # keep the earlier choice; pass --travel/--local to change
    ok = _git_flow(ws, mode=mode, interactive=sys.stdin.isatty(), assume_yes=args.yes)
    return 0 if ok else 1


def cmd_privacy(args) -> int:
    from . import privacy

    ws = _load(args)
    if args.action in (None, "report"):
        print("What this mishmish keeps, whom it's about, and whether git has it. Nothing is changed by looking.")
        print(privacy.text(ws))
        waiting = [row["name"] for row in privacy.exposed(ws) if row["state"] is None]
        if waiting:
            print(garden.dim(f"Keep one on this computer: mishmish privacy copy {waiting[0]}  (then look, then: use)"))
        print(garden.dim("MEMORY.md, TOOLS.md and lessons travel with the project. Move personal lines out of them into USER.md."))
        return 0
    try:
        if args.action == "restore":
            print(privacy.restore(ws, args.name, set_aside_newer=args.set_aside))
        else:
            print((privacy.copy if args.action == "copy" else privacy.use)(ws, args.name))
    except (ValueError, OSError) as e:
        print(f"  {garden.paint('✗', 'poppy')} {e}")
        return 1
    return 0


def _load(args) -> Workspace:
    return Workspace.load(args.home)


def cmd_garden(args) -> int:
    """All your projects. `moved` and `separate` are about the one you are in."""
    from . import garden_view, registry

    try:
        garden_view.check()
        if args.action == "list":
            print(garden_view.text())
        elif args.action in ("hide", "show"):
            project = garden_view.named(args.id or "")
            registry.hide(project, args.action == "hide")
            print("Left out of the list. Nothing in it changed." if args.action == "hide" else "It is on the list again.")
        else:
            print(registry.settle(_load(args), args.action))
    except (OSError, ValueError) as error:
        print(f"✗ {error}")
        return 1
    return 0


def cmd_share(args) -> int:
    """One thing from this project to another one, or to the hive. Without --code it only shows what would go."""
    from uuid import uuid4

    from . import sharing
    from .safety import printable

    ws, words = _load(args), args.what
    try:
        if args.action == "list":
            found = sharing.view(ws)
            print("Other projects (use the start of an ID after --to, or hive):")
            for each in found["projects"]:
                print(f"  {each['id'][:8]}  {each['title']} · {each['folder']} · link {each['link']}")
            print("What can go:" if found["items"] else "Nothing can go yet: only lessons and skills that you let others read.")
            for each in found["items"]:
                print(f"  {each['id']}  {printable(each['title'])}")
            for each in found["receipts"]:
                print(f"  {'→' if each['way'] == 'sent' else '←'} {each['other_title']} · {each['kind']} {printable(each['title']) or each['item']} · {each['state']} · {each['id']}")
                if each["summary"]:
                    print(f"      {printable(each['summary'])}")
            return 0
        if args.action == "result":
            shown = sharing.preview_result(ws, words[0] if words else "")
            if args.code:
                sharing.bring_back(ws, words[0], args.code)
                print("Kept with this project's receipts: mishmish share")
                return 0
            print(f"{printable(shown['text'])}\n\nTaken out: {', '.join(shown['removed']) or 'nothing'}. Keep this summary here: add --code {shown['code']}")
            return 0
        if not args.to:
            raise ValueError("Say where: --to ID (see mishmish share), or --to hive.")
        to = sharing.named(args.to)
        if args.action in ("open", "close"):
            print(sharing.set_link(ws, to, args.action == "open"))
            return 0
        if args.action == "assign":
            order = sharing.WorkOrder(" ".join(words), args.program, args.read_only, tuple(args.check or ()))
            shown = sharing.preview_work(ws, to, order)
            if args.code:
                done = sharing.assign(ws, to, order, args.code, uuid4().hex)
                print(f"It is in {shown['to']['title']} as mission {done['item']}, and waits for your approval there.")
                return 0
            print(f"For {shown['to']['title']}:\n\n{printable(shown['goal'])}\n")
        else:
            options = {"title": args.title, "text": args.text, "conflict": args.conflict or ""}
            item = words[0] if words else ""
            shown = sharing.preview(ws, to, item, **options)
            if args.code:
                done = sharing.send(ws, to, item, args.code, **options)
                print(f"Sent to {shown['to']['title']}. {shown['after']} Receipt {done['id']}.")
                return 0
            print(f"To {shown['to']['title']}: {printable(shown['title'])}\n\n{printable(shown['text'])}\n")
            if shown["tags"]:
                print(f"Tags: {', '.join(shown['tags'])}")
            if shown["conflict"]:
                print(f"Something with that name is there:\n{printable(shown['conflict']['text'])}\nChoose: --conflict {' or --conflict '.join(shown['choices'])}")
        if shown["removed"]:
            print(f"Taken out: {', '.join(shown['removed'])}.")
        if shown["mentions"]:
            print(f"It still names: {', '.join(shown['mentions'])}.")
        print(f"{shown['after']}\nNothing was sent. To send exactly this, add --code {shown['code']}")
        return 0
    except (OSError, ValueError) as error:
        print(f"✗ {error}")
        return 1


def _opened(args) -> Workspace:
    """For the commands that stay open: the project joins the Garden, and one that was moved or copied says so."""
    from . import projects, registry

    ws = _load(args)
    try:
        projects.remember(ws)
    except (OSError, ValueError):
        pass  # what counts on it says why (registry.refusal)
    unsettled = registry.refusal(ws)
    if unsettled:
        print(f"⚠ {unsettled}", file=sys.stderr)
    return ws


def cmd_auth(args) -> int:
    return 0 if _auth_flow(_load(args), args.provider) else 1


def cmd_mcp(args) -> int:
    from .mcp_server import run_mcp

    run_mcp(_load(args))
    return 0


def _agent(ws: Workspace):
    from .agent import Agent

    return Agent(ws)


def _consent_flow(ws: Workspace) -> None:
    """Asked once per computer, per program: until answered, only local backups can step in."""
    from . import brains, homestore

    if not sys.stdin.isatty():
        return
    for program in brains.pending_consent(ws):
        label = brains.LABELS[program]
        print(f"\n{label} is installed on this computer. If your main brain runs out, may I use it as a backup?")
        print(garden.dim("  It would see the conversation and use that account's allowance. This applies to every "
                         "project here;\n  `mishmish brain block` excludes one project."))
        homestore.set_consent(program, _yes(f"Use {label} as a backup?", default=False))


def _start_login_checks(agent) -> None:
    """Now and then, run the vendors' free status commands, so an expired login shows up before it's needed."""
    import threading

    from .router import LOGIN_SWEEP_SECONDS
    from .tools import send_notification

    def notify(text: str) -> None:
        print(f"\n  {garden.dim(text)}")
        try:
            send_notification(agent.ws, f"{agent.ws.name}: {text}")
        except Exception:
            pass

    def loop() -> None:
        while True:
            try:
                agent.router.sweep_logins(notify)
            except Exception:
                pass
            time.sleep(LOGIN_SWEEP_SECONDS / 6)

    if agent.router is not None:
        threading.Thread(target=loop, daemon=True, name="mishmish-logins").start()


def _start_comeback(agent, show: Callable[[str], None] | None = None):
    """While mishmish runs: when a real brain gets its allowance back and work is queued, finish it or say so."""
    from .legume import Comeback
    from .tools import send_notification

    def notify(text: str) -> None:
        (show or (lambda t: print(f"\n  {garden.dim(t)}")))(text)
        try:
            send_notification(agent.ws, f"{agent.ws.name}: {text}")
        except Exception:
            pass

    if getattr(agent, "router", None) is None:
        return None
    return Comeback(agent, notify).start()


def _announce_rehome(ws) -> None:
    """At launch, if the home brain is out of allowance, refresh the readings and move to the account with the most left."""
    from . import quota_refresh

    line = quota_refresh.rehome_if_exhausted(ws)
    if line:
        print(f"  {line}", flush=True)


def cmd_chat(args) -> int:
    from .channels.manager import MANAGER
    from .channels.terminal import run_terminal

    ws = _opened(args)
    _announce_rehome(ws)
    _consent_flow(ws)
    agent = _agent(ws)
    _start_login_checks(agent)
    _start_comeback(agent)
    _update_notice()
    _whatsnew_notice(ws)
    _owner_notice(ws)
    MANAGER.attach(agent)  # lets the mishmish start channels it sets up during the conversation
    if not getattr(args, "no_channels", False):
        MANAGER.start_enabled()
    run_terminal(agent)  # makes the scheduled checks too
    return 0


def _print_brain_summary(ws) -> None:
    """Which brain and model will answer. Showing this must never stop the mishmish from starting."""
    from .brain_cli import status_lines

    try:
        print("\n".join(f"  {line}" for line in status_lines(ws)) + "\n", flush=True)
    except Exception:
        pass


def cmd_serve(args) -> int:
    """Run every enabled channel without a terminal REPL (e.g. on a server)."""

    from .channels.manager import MANAGER

    from .activity import ActivityLog, LONG_PREVIEW_CHARS, is_live_terminal, preview, serving_bar, showing_status
    from .heartbeat import describe
    from .runtime import Runtime, open_missions, scheduled
    from .watches import CHECKS, HEARTBEAT, MISSIONS

    ws = _opened(args)
    _announce_rehome(ws)
    agent = _agent(ws)
    live = is_live_terminal(sys.stdout)  # output going to a file may be kept, so a command's arguments never go there
    activity = ActivityLog(show_commands=lambda: live and ws.shows_commands)
    agent.watcher = activity
    _start_login_checks(agent)
    _start_comeback(agent, lambda text: activity.say("legume", text))
    MANAGER.attach(agent)
    _owner_notice(ws)
    started = MANAGER.start_enabled()
    due, missions = scheduled(ws), open_missions(ws)
    working = bool(due or missions)
    if started:
        _whatsnew_message(ws)
    if not started and not working:
        print("Nothing to serve: no channels, no heartbeat, no checks and no mission to go on with. Run `mishmish setup telegram` or `mishmish heartbeat --on`.")
        return 1

    def log(result) -> None:
        activity.say("heartbeat", f"{f'{result.title}: ' if result.title else ''}{result.outcome}: {preview(result.message, LONG_PREVIEW_CHARS)}"
                     + (f" (sent via {', '.join(result.delivered_to)})" if result.delivered_to else ""))

    runtime = Runtime(ws, agent, "serve", (CHECKS, MISSIONS), log).start()
    own = len([watch for watch in due if watch != HEARTBEAT])
    parts = started + ([f"heartbeat ({describe(ws)})"] if HEARTBEAT in due else []) + (
        [f"{own} scheduled check{'s' if own != 1 else ''}"] if own else []) + (
        [f"{len(missions)} mission{'s' if len(missions) != 1 else ''} to go on with"] if missions else [])
    print(f"{ws.name} is serving: {', '.join(parts)} (Ctrl-C to stop)")
    _print_brain_summary(ws)
    try:
        with showing_status(serving_bar(ws, activity), activity):
            while (any(MANAGER.is_running(name) for name in started)) or (working and not started):
                time.sleep(1)
    finally:
        runtime.stop()
    return 1


def cmd_telegram(args) -> int:
    from . import registry
    from .channels.telegram_bot import run_telegram

    ws = _load(args)
    if refused := registry.refusal(ws):
        print(f"⚠ {refused}")
        return 1
    if "telegram" in ws.pending_channel_import():
        print(f"⚠ {ws.pending_channel_notice()[0]}")
        return 1
    token = ws.credential("telegram_bot_token")
    if not token:
        print("No Telegram bot token. Run `mishmish setup telegram` or set TELEGRAM_BOT_TOKEN.")
        return 1
    _owner_notice(ws)
    run_telegram(_agent(ws), token)
    return 0


def cmd_setup(args) -> int:
    return _setup_channel_flow(_load(args), args.channel)


def cmd_discord(args) -> int:
    from . import registry
    from .channels.discord_bot import run_discord

    ws = _load(args)
    if refused := registry.refusal(ws):
        print(f"⚠ {refused}")
        return 1
    if "discord" in ws.pending_channel_import():
        print(f"⚠ {ws.pending_channel_notice()[-1]}")
        return 1
    token = ws.credential("discord_bot_token")
    if not token:
        print("No Discord bot token. Run `mishmish setup discord` or set DISCORD_BOT_TOKEN.")
        return 1
    _owner_notice(ws)
    run_discord(_agent(ws), token)
    return 0


def cmd_ask(args) -> int:
    ws = _load(args)
    text = " ".join(args.message) if args.message else sys.stdin.read()
    def on_event(event) -> None:
        if event.kind == "brain":  # keeps stdout clean for scripts that read the answer
            print(event.data["text"], file=sys.stderr)

    print(_agent(ws).run(text, session_id=args.session, channel="cli", on_event=on_event))
    return 0


def cmd_status(args) -> int:
    ws = _load(args)
    from .channels.manager import channel_status

    from . import auth

    from . import brain_cli

    active = brain_cli.active_brain(ws)
    kind = active.kind if active else None
    signed_in = {True: "signed in", False: "NOT signed in", None: "can't check the sign-in"}
    if kind is None:
        brain = "none (all blocked)"
    elif kind == "anthropic" and ws.config["anthropic"].get("auth") == "oauth":
        profile = ws.config["anthropic"].get("profile")
        signed = "signed in" if auth.anthropic_profile_exists(profile) else "NOT signed in"
        brain = f"Claude via browser sign-in (profile '{profile}', {signed})"
    elif kind == "anthropic":
        brain = f"Claude via API key ({'set' if ws.credential('anthropic_api_key') else 'missing'})"
    elif kind == "claude_code":
        brain = f"Claude subscription via Claude Code ({signed_in[brain_cli.login_ok(ws, active)]})"
    elif kind == "codex":
        brain = f"ChatGPT via Codex CLI ({signed_in[brain_cli.login_ok(ws, active)]})"
    elif kind == "ollama":
        brain = "local model via Ollama"
    else:
        brain = f"OpenAI via API key ({'set' if ws.credential('openai_api_key') else 'missing'})"
    for warning in ws.pending_channel_notice():
        print(f"⚠ {warning}")
    print(f"name:       {ws.emoji} {ws.name}{'  (not born yet: BOOTSTRAP.md pending)' if ws.is_bootstrapping else ''}")
    print(f"workspace:  {ws.root}")
    print(f"brain:      {brain}")
    print(f"model:      {brain_cli.model_text(ws, active) if active else '-'}")
    for line in brain_cli.status_lines(ws):
        print(line)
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
    from .policy import from_a_turn

    if parts[0] == "brains" and (len(parts) == 1 or parts[1] in ("preset", "use_results")) and from_a_turn():
        print("✗ Only you change this, never a brain or anything it starts: it decides where what you say may go.")
        return 1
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
    from .schedule import zone
    from .watches import heartbeat_lines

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
    if args.timezone is not None:
        updates["timezone"] = "" if args.timezone.lower() == "computer" else args.timezone
        try:
            if updates["timezone"]:
                zone(updates["timezone"])
        except ValueError as e:
            print(e)
            return 1
    if updates:
        ws.save_config({"heartbeat": updates})
    path = ws.ensure_heartbeat_file()

    if args.now:
        print(garden.dim("  Checking on the garden…"))
        result = hb.beat(_agent(ws), force=True)
        icon = {hb.HEALTHY: "🌿", hb.UNHEALTHY: "🌼", hb.SKIPPED: "·", hb.UNKNOWN: "🥀"}[result.outcome]
        print(f"{icon} {result.outcome}: {result.message}")
        if result.delivered_to:
            print(garden.dim(f"  sent via {', '.join(result.delivered_to)}"))
        return 0 if result.outcome != hb.UNKNOWN else 1

    print(f"💓 heartbeat: {hb.describe(ws)}")
    print(garden.dim(f"   checklist: {path}"))
    for line in heartbeat_lines(ws):
        print(garden.dim(f"   {line}"))
    if not hb.checklist(ws):
        print(garden.dim("   Add checks to HEARTBEAT.md (or ask your mishmish: \"keep an eye on …\"); until then beats are skipped."))
    if ws.config["heartbeat"].get("enabled"):
        print(garden.dim("   It beats while `mishmish chat` or `mishmish serve` is running. Try one now: mishmish heartbeat --now"))
    else:
        print(garden.dim("   Turn it on with: mishmish heartbeat --on"))
    return 0


REACH_TEXT = {"project": "Chats read the project and the folders listed in safety.read_paths.",
              "home": "Chats may read your home folder, except the common places for keys, tokens, passwords and browser data (a list, so not everything). They still can't write outside the project.",
              "everything": "⚠️  Chats may read anything on this computer, secrets included. They still can't write outside the project."}


def cmd_permissions(args) -> int:
    from . import permissions

    ws = _load(args)
    if getattr(args, "profile", None):
        permissions.set_profile(ws, args.profile)
    print(permissions.report(ws, "cli" if args.command == "doctor" else "terminal", args.command == "doctor"))
    return 0


def cmd_safety(args) -> int:
    from . import brains, safety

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
            changed = safety.set_mode(ws, args.mode)
            if changed:
                print(f"{', '.join(changed)}: had its own, looser mode; it follows {args.mode} now. "
                      f"(Want one channel looser? mishmish safety free --channel {changed[0]})\n")
    if args.timeout is not None:
        ws.save_config({"safety": {"timeout_seconds": args.timeout}})
    if getattr(args, "reach", None):
        ws.save_config({"safety": {"reach": args.reach}})  # saved on this computer only: a project can't set it
        print(REACH_TEXT[args.reach] + "\n")
    if getattr(args, "codex_root", None):
        ws.save_config({"codex": {"terminal_root": args.codex_root}})
        print("Restart any open terminal chat to use this directory.")
    if args.codex_full_access:
        on = args.codex_full_access == "on"
        ws.save_config({"codex": {"bypass_sandbox": on}})  # saved on this computer only: a project can't set it
        print(("⚠️  Codex now runs with full access when safety is `free`: no sandbox, no approvals."
               if on else "Codex keeps its sandbox.") + "\n")

    cfg = ws.config["safety"]
    print(garden.dim(f"   chats may read: {cfg.get('reach') or 'project'}"
                     + (f" + {', '.join(cfg.get('read_paths') or [])}" if cfg.get("read_paths") else "")))
    icons = {"free": "🌿", "careful": "🌼", "strict": "🛡️"}
    print(f"{icons[safety.mode_for(ws, None)]} safety: {safety.mode_for(ws, None)}"
          f"  {garden.dim('(free = never asks · careful = asks before risky actions, the default · strict = asks before everything but reading)')}")
    for channel, mode in sorted((cfg.get("channels") or {}).items()):
        print(f"   {channel}: {mode}")
    print(garden.dim(f"   unanswered requests are denied after {int(cfg.get('timeout_seconds') or 600)}s · "
                     f"{len(safety.rules(ws))} 'always allow' rule(s): mishmish rules"))
    from .providers.codex_backend import CodexBackend

    print(f"   Codex terminal directory: {CodexBackend(ws).working_directory('terminal')} "
          "(mish safety --codex-root project|workspace|shell)")
    from .permissions import profile

    level = profile(ws, "terminal")
    if level != "legacy":
        print(f"   Local permissions: {level} · managed actions through Mishmish · mish permissions")
    elif any(spec.kind == "codex" for spec in brains.resolve_chain(ws)) and safety.mode_for(ws, None) != "free":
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
    from . import skill_growth, skills

    ws = _load(args)
    try:
        if args.action == "new":
            if not args.target:
                print("Usage: mishmish skills new NAME --description \"what it does and when to use it\"")
                return 1
            skill = skills.create(ws, args.target, args.description or "")
            print(f"{garden.paint('✓', 'leaf')} New skill: {skill.file}")
            print(garden.dim("   Write the steps in SKILL.md (or ask your mishmish to). Helper scripts go in the same folder."))
            for line in skill_growth.still_off(ws, [skill.path.name]):
                print(f"   {line}")
        elif args.action == "show":
            skill = skills.get(ws, args.target or "")
            print(skill.read().rstrip())
            print(garden.dim(f"\n   {skill.path}" + (f"  · files: {', '.join(skill.files())}" if skill.files() else "")))
        elif args.action == "install":
            if not args.target:
                print("Usage: mishmish skills install PATH | GIT_URL | HIVE_SKILL_NAME")
                return 1
            names = skills.install(ws, args.target, overwrite=args.force)
            for name in names:
                print(f"{garden.paint('✓', 'leaf')} installed {name}")
            off = skill_growth.still_off(ws, names)
            for line in off:
                print(f"   {line}")
            print(garden.dim(("   " if len(off) == len(names) else "   You can use it now. " if not off else "   You can use the others now. ")
                             + "Groups and the hive get it once you look at it: mishmish knowledge review"))
        elif args.action == "grow":
            found = skill_growth.drafts(ws)
            if args.target:
                name = skill_growth.accept(ws, args.target, args.version or "")
                off = skill_growth.still_off(ws, [name])
                print(f"{garden.paint('✓', 'leaf')} Saved the skill {name}. " + (off[0] if off else "Only you use it so far."))
            for draft in found if not args.target else ():
                print(f"{skill_growth.describe(draft)}\n")
                print(garden.dim(f"   Yes: mishmish skills grow {draft['lesson']} {draft['code']}\n   No:  mishmish skills decline {draft['lesson']}\n"))
            if not found and not args.target:
                print(f"No lesson is ready. One is offered once it helped in {skill_growth.NEEDED} separate pieces of work: mishmish experience evidence")
        elif args.action == "decline":
            skill_growth.decline(ws, args.target or "")
            print("Fine. It isn't offered again unless the lesson changes.")
        elif args.action in ("on", "off"):
            print(skill_growth.turn(ws, args.target or "", args.action == "on"))
        elif args.action == "versions":
            for row in skill_growth.versions(ws, args.target or ""):
                print(f"  {row['version']}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(row['at']))}  "
                      + ("in use · " if row["current"] else "") + ("reviewed" if row["reviewed"] else "not reviewed") + garden.dim(f" · {row['why']}"))
            print(garden.dim("   Go back: mishmish skills restore NAME VERSION"))
        elif args.action == "restore":
            print(skill_growth.restore(ws, args.target or "", args.version or ""))
        elif args.action == "remove":
            print(f"Removed {skills.remove(ws, args.target or '')}")
        elif args.action == "share":
            print(f"{garden.paint('✓', 'leaf')} shared with the hive: {skills.share(ws, args.target or '')}")
        else:
            found, off = skills.known_to_you(ws), skill_growth.turned_off(ws)
            if not found:
                print("No skills yet. Ask your mishmish to \"save that as a skill\", or: mishmish skills new NAME")
                return 0
            width = max(len(s.name) for s in found)
            for s in found:
                where = garden.dim((f" ({s.source})" if s.source != "own" else "") + (" (off)" if s.path.name in off else ""))
                print(f"  {garden.paint('✿', 'leaf')} {s.name:<{width}}  {s.description}{where}")
            ready = len(skill_growth.drafts(ws))
            if ready:
                print(f"\n   {ready} lesson(s) proved themselves and could become a skill: mishmish skills grow")
            print(garden.dim("\n   mishmish skills show NAME · new · install · share · remove · grow · versions · restore · off · on"))
    except (ValueError, OSError) as e:
        print(f"✗ {e}")
        return 1
    return 0


def cmd_knowledge(args) -> int:
    """The same words, and the same answers, as /knowledge in the chat."""
    from . import knowledge, policy

    ws = _load(args)
    reply = knowledge.command(ws, " ".join(["/knowledge", args.action, *args.words]), "cli")
    print(reply.replace("/knowledge", "mishmish knowledge"))
    return 1 if reply.startswith("✗") or not policy.knowledge(ws, "cli").allowed else 0


def cmd_experience(args) -> int:
    from . import experience as xp
    from . import learning
    from .safety import printable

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
            if lessons or new_skills:
                print(garden.dim("   Only you see them until you look at them: mishmish knowledge review"))
        elif args.action == "search":
            from . import context

            hits = xp.search(ws, " ".join(args.ids), who=context.at_this_computer(ws))
            if not hits:
                print("No lessons match.")
            for score, lesson in hits:
                origin = f" · {lesson.source}" if lesson.where == "hive" else ""
                print(f"  [{lesson.kind}] {garden.bold(lesson.title)}{garden.dim(origin)}\n    {lesson.body.splitlines()[0][:140]}")
        elif args.action == "review":
            waiting = [l for l in xp.own_lessons(ws) if xp.unreviewed(l)]
            if args.ids:
                for lesson_id in args.ids:
                    lesson = xp.review(ws, lesson_id)
                    print(f"{garden.paint('✓', 'leaf')} trusted: {lesson.title}")
            elif not waiting:
                print("No lessons are waiting for review.")
            else:
                print("The mishmish or a helper worked these out, and only you can see them. They may repeat a private chat, or come\n"
                      "from hostile content. Once you trust one, it can travel with the project and be read in groups:")
                for lesson in waiting:
                    print(f"\n  [{lesson.kind}] {garden.bold(printable(lesson.title))}  {garden.dim(lesson.id + ' · ' + lesson.source)}"
                          f"\n    {printable(lesson.body)}")
                print(garden.dim("\n   Trust one: mishmish experience review ID · drop one: mishmish experience forget ID"))
        elif args.action == "evidence":
            from . import evidence

            print(evidence.report(ws, args.ids[0] if args.ids else ""))
        elif args.action in ("worked", "failed"):
            from . import evidence

            if not args.ids:
                print(f"Usage: mishmish experience {args.action} ID [why]   (ids: mishmish experience evidence)")
                return 1
            print(f"{garden.paint('✓', 'leaf')} {evidence.judge(ws, args.ids[0], args.action, ' '.join(args.ids[1:]))}")
        elif args.action == "forget":
            for lesson_id in args.ids:
                xp.forget(ws, lesson_id)
                print(f"Forgot {lesson_id}")
        elif args.action == "learn":
            spec = learning.main_spec(ws)
            if spec is None:
                print(f"✗ {learning.no_brain(ws)}")
                return 1
            print(garden.dim("  Reading your project's docs and past chats with " + spec.label + ". This can take a minute."))
            print(learning.summary(learning.learn_from_history(ws, spec, lambda text: print(garden.dim("  " + text)))))
        elif args.action == "about":
            known = learning.preferences(ws)
            print(f"{ws.emoji} {ws.name} has learned {len(known)} thing(s) about you · learning is {learning.mode(ws)}"
                  + garden.dim("  (/learning verbose|quiet|off in the chat)"))
            for item in known:
                print(f"  • {garden.bold(printable(item.trait))}: {printable(item.detail)}  {garden.dim(item.learned)}")
            if not known:
                print(garden.dim("  Nothing yet. It learns as you talk, or run: mishmish experience learn"))
        elif args.action == "unlearn":
            for trait in args.ids:
                print(f"Forgot: {trait}" if learning.forget_preference(ws, trait) else f"I don't know '{trait}' about you.")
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
    except (ValueError, OSError) as e:
        print(f"✗ {e}")
        return 1
    return 0


def cmd_dashboard(args) -> int:
    from . import projects
    from .compat import getenv
    from .dashboard import run_dashboard

    if args.pick:
        ws = projects.last()
    elif args.home or getenv("HOME"):
        ws = _load(args)  # you named one, so it's an error if it isn't there
    else:
        try:
            ws = _load(args)
        except WorkspaceError:
            ws = None  # the page offers to create one
    configured = ws.config["dashboard"].get("port") if ws else None
    return run_dashboard(ws, host=args.host, port=args.port or int(configured or 7766), open_browser=not args.no_open,
                         with_channels=args.channels, pick=args.pick)


def cmd_launcher(args) -> int:
    from . import launcher

    try:
        path = launcher.create(Path(args.dir).expanduser() if args.dir else None)
    except launcher.LauncherError as e:
        print(f"✗ {e}")
        return 1
    print(f"{garden.paint('✓', 'leaf')} Double-click this to open your mishmish: {path}")
    return 0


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


def _whatsnew_notice(ws: Workspace) -> None:
    """Shown once after an update, only where someone can read it. A note must never stop the mishmish from starting."""
    from . import whatsnew

    try:
        if not sys.stdout.isatty():
            return
        note = whatsnew.once_after_update(ws)
        if note:
            print(f"\n{note}\n")
            print(garden.dim("  See this again: /whatsnew"))
            whatsnew.mark_seen()
    except Exception:
        pass


def _owner_notice(ws: Workspace) -> None:
    """Accounts nobody has said are the owner's can only chat, which looks broken unless you are told why. Shown until you answer."""
    from . import owner

    try:
        if note := owner.notice(ws):
            print(f"{garden.paint('⚠', 'poppy')} {note}", flush=True)
    except Exception:  # a reminder must never stop the mishmish from starting
        pass


def _whatsnew_message(ws: Workspace) -> None:
    """`mishmish serve` has no terminal to read, so the note goes to your chats. Only a note that arrived counts as seen."""
    from . import whatsnew
    from .tools import send_notification

    try:
        note = whatsnew.once_after_update(ws)
        if note and send_notification(ws, note)[0]:
            whatsnew.mark_seen()
    except Exception:
        pass


def cmd_whatsnew(args) -> int:
    from .whatsnew import command_text

    print(command_text(args.all))
    return 0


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

    channel = "main" if getattr(args, "main", False) else "stable" if getattr(args, "stable", False) else None
    switching = False
    if install.kind == "git":
        try:
            retargeted = updater.retarget(install, channel)
        except RuntimeError as e:
            print(f"✗ {str(e)[0].upper()}{str(e)[1:]}.")
            return 1
        switching = retargeted.ref != install.ref
        install = retargeted
        print(f"🔍 Looking for a newer mishmish ({install.ref or updater.DEFAULT_REF} · {updater.short(install.commit)})…")
        status = updater.check(install)
        if status.error:
            print(f"✗ {status.error[0].upper()}{status.error[1:]}.")
            return 1
        if not status.available and not args.force and not switching:
            print(f"{garden.paint('✓', 'leaf')} You have the newest mishmish.")
            return 0
        if status.available:
            print(f"🌸 A new mishmish is available: {updater.short(install.commit)} → {updater.short(status.latest)}"
                  + (f" ({status.ref})" if status.ref else ""))
            for title in updater.changes(install.commit, status.latest):
                print(f"   • {title}")
        if args.check:
            if status.available:
                print("Run `mishmish update` to get it.")
            return 0
    elif args.check:
        return 1

    if install.kind == "git" and status.ref:
        install = replace(install, ref=status.ref)  # reinstall what the check found: the newest release, or the branch
    cmd = updater.upgrade_command(install)
    if cmd is None:
        print("✗ I don't know how this mishmish was installed, so I can't update it safely. Reinstall with:")
        print(f"   {updater.reinstall_hint()}")
        return 1
    print(garden.dim(f"   {' '.join(cmd)}"), flush=True)  # flush: show this before the installer's own output
    code = updater.run_upgrade(cmd)
    if code != 0:
        print("✗ The update didn't finish (see above). Your current mishmish still works.")
        print(f"   To get the newest one anyway, run the installer (it keeps your mishmishes): {updater.reinstall_hint()}")
        return code
    if sys.platform == "win32" and "tool" in cmd:
        print("✓ Updating in a new window. Close every other mishmish (chat, dashboard, serve) so it can finish.")
        print("   When it says Done, start mishmish again.")
    else:
        print(f"{garden.paint('✓', 'leaf')} Updated. Your mishmishes keep their memories; restart any running "
              "`mishmish chat` or `mishmish serve` to use the new version.")
        print(garden.dim("   See what changed: mishmish whatsnew"))
    return 0


def _run_installer(command: list[str]) -> int:
    import subprocess

    try:
        return subprocess.run(command).returncode
    except OSError:
        return 1


def _add_local(ws: Workspace, role: str, model: str | None) -> int:
    from . import brain_cli

    install = _run_installer if sys.stdin.isatty() else None  # an installer may ask for your password
    return brain_cli.add_local(ws, role, model, print, lambda question: _yes(question, default=False), install=install)


def _add_brain(ws: Workspace, args) -> int:
    from . import auth, brain_cli, brains, homestore

    name = args.names[0] if args.names else ""
    if args.email:
        if name != "claude_code" or not args.account:
            print("--email works when adding a Claude Code account: mishmish brain add claude_code --account NAME --email ADDRESS")
            return 1
        auth.check_email(args.email)  # before the folder exists, so a typo doesn't leave an empty account behind
    if name in ("legume", "worker"):
        return _add_local(ws, name, args.model)
    if name in brains.API_KINDS:
        cap = args.cap
        if cap is None and sys.stdin.isatty():
            try:
                cap = float(_ask("Monthly spending cap in dollars", "20"))
            except ValueError:
                cap = None
        if cap is None:
            print("A paid brain needs a monthly cap: pass --cap DOLLARS.")
            return 1
        if name == "anthropic" and not ws.credential("anthropic_api_key") and ws.config["anthropic"].get("auth") != "oauth":
            key = _ask("Anthropic API key (sk-ant-...)", secret=True) if sys.stdin.isatty() else ""
            if not key:
                print("No API key, so nothing was changed. Set ANTHROPIC_API_KEY or run this in a terminal.")
                return 1
            ws.save_credentials(anthropic_api_key=key)
        if name == "openai" and not ws.credential("openai_api_key") and not ws.config["openai"].get("base_url"):
            key = _ask("OpenAI API key (sk-...)", secret=True) if sys.stdin.isatty() else ""
            if not key:
                print("No API key, so nothing was changed. Set OPENAI_API_KEY or run this in a terminal.")
                return 1
            ws.save_credentials(openai_api_key=key)
        print(brain_cli.add_api(ws, name, cap, args.model))
        return 0
    if name in brains.PROGRAMS:
        if not brains.program_path(ws, name):
            print(f"{brains.LABELS[name]} isn't installed on this computer.")
            return 1
        if args.account and not _add_account(ws, name, args.account, args.email):
            return 1
        homestore.set_consent(name, True)
        print(f"{brains.LABELS[name]} can now be used as a backup on this computer.")
        return 0
    print("Add one of: legume, worker, anthropic, openai, codex, claude_code.")
    return 1


def _add_account(ws: Workspace, kind: str, account: str, email: str | None = None) -> bool:
    """A new account in its own folder, signed in with the vendor's own command. Adding one never switches to it."""
    from . import accounts, brains

    accounts.add(kind, account)
    print(f"Signing in to a new {brains.LABELS[kind]} account, {account}. Its login stays in its own folder.")
    if _brain_login(ws, kind, account, email) != 0:
        print(f"✗ Not signed in. The account is listed but won't work until you do: {accounts.login_command(kind, account)}")
        return False
    print(f"✓ Added. Switch to it any time: /brain account {kind} {account} in a chat, "
          f"or mishmish brain use {kind} --account {account}")
    return True


def _offer_second_account(ws: Workspace) -> None:
    """Asked once per computer, right after signing in, so that when this account runs out another is one tap away."""
    from . import accounts, auth, brain_cli

    offer = brain_cli.second_account_offer(ws) if sys.stdin.isatty() else None
    if not offer:
        return
    kind, service, email = offer["kind"], offer["service"], offer["email"]
    print(f"\nYou're signed in as {email}. Do you have another {service} account?")
    print(garden.dim("  Add it now, and when this one runs out mishmish offers it with one tap. It never switches by itself."))
    wanted = _yes(f"Add another {service} account?", default=False)
    brain_cli.second_account_answered(kind)  # yes or no, it isn't asked again
    later = f"Later: mishmish brain add {kind} --account NAME, or the Accounts card on the dashboard's Brains page."
    if not wanted:
        print(garden.dim(f"  {later}"))
        return
    name = _ask("A short name for it, like work or personal")
    if not accounts.valid_name(name):
        print(f"✗ A name uses letters, numbers, - and _. Nothing was added. {later}")
        return
    wanted_email = _ask("Its email, to fill in the sign-in page (blank to choose there)") if kind == "claude_code" else ""
    try:
        if wanted_email:
            auth.check_email(wanted_email)
        _add_account(ws, kind, name, wanted_email or None)
    except ValueError as e:
        print(f"✗ {e} {later}")


SIGN_IN_SITE = {"claude_code": "claude.ai", "codex": "chatgpt.com"}


def _browser_ready(ws: Workspace, kind: str, account: str, email: str | None) -> bool:
    """The vendor's page signs in whoever the browser is already signed in as, whatever email was asked for.

    So when another account could be picked up by mistake, say which one it must be, and wait for the owner's OK.
    """
    from . import accounts, brain_cli

    others = sorted({brain_cli.identity(ws, kind, a).get("email") for a in accounts.all_accounts(kind) if a != account} - {None})
    if not others or not sys.stdin.isatty():
        return True
    site, wanted = SIGN_IN_SITE[kind], email or f"the account you want for {account}"
    print(f"\nBefore the browser opens: {site} must be signed in as {wanted}, or signed out.")
    print(f"If it's signed in as {', '.join(others)}, that account is signed in instead. "
          f"Sign out at {site}, or switch account there, first.")
    try:
        _ask("Press Enter when your browser is ready (Ctrl-C to stop)")
    except (EOFError, KeyboardInterrupt):
        print(f"\nNothing was signed in. When you're ready: {accounts.login_command(kind, account)}")
        return False
    return True


def _brain_login(ws: Workspace, name: str, account: str | None, email: str | None = None) -> int:
    from . import accounts, auth, brain_cli, brains

    account = account or accounts.DEFAULT
    if email and name != "claude_code":
        raise ValueError("Only Claude Code can start a sign-in with a chosen email.")
    accounts.require(name, account)
    if name in accounts.ENV_VAR:
        env = accounts.env_for(name, account)
        if not _browser_ready(ws, name, account, email):
            return 1
        if name == "codex":
            ok = auth.codex_login(ws.config["codex"].get("command") or "codex", device_auth=auth.is_headless(), env=env)
        else:
            ok = auth.claude_login(brains.claude_command(ws), env=env, email=email)
        for line in brain_cli.sign_in_report(ws, name, account, email) if ok else []:
            print(line)
        return 0 if ok else 1
    if name == "anthropic" and ws.config["anthropic"].get("auth") == "oauth":
        return 0 if auth.anthropic_login(ws.config["anthropic"].get("profile") or "mishmish", no_browser=auth.is_headless()) else 1
    if name in brains.API_KINDS:
        print("This brain uses an API key. Set it with `mishmish auth`.")
        return 1
    print(f"I don't know how to sign in to {name}.")
    return 1


def cmd_brain(args) -> int:
    from . import brain_cli, brain_record, brains, homestore

    ws = _load(args)
    action = args.action
    names = args.names
    try:
        if action == "show":
            _consent_flow(ws)
            for line in brain_cli.status_lines(ws) + [""] + brain_cli.chain_lines(ws):
                print(line)
            print("\nAll configured brains: mishmish brain list")
        elif action == "mode":
            print(brain_cli.set_mode(ws, names[0]) if names else f"Switch mode: {ws.config['brains'].get('mode')}. "
                  "Change it with: mishmish brain mode auto|ask|off")
        elif action == "preset":
            print(brain_cli.set_preset(ws, names[0]) if names else brain_cli.preset_text(ws))
        elif action == "why":
            print(brain_cli.why_text(ws))
        elif action == "price":
            print(brain_cli.set_price(ws, *names[:3]) if names else brain_cli.price_text(ws))
        elif action == "results":
            print(brain_cli.set_results(ws, names[0]) if names else brain_record.text(ws))
        elif action == "use":
            if not names:
                print("Usage: mishmish brain use NAME [--account ACCOUNT [--project]]")
                return 1
            if args.account and not args.project:
                print(brain_cli.use_account(ws, names[0], args.account, False))
            else:
                target = f"{names[0]}@{args.account}" if args.account else names[0]
                print(brain_cli.use_here(ws, target))
        elif action == "everywhere":
            print(brain_cli.everywhere(ws))
        elif action == "rename":
            from . import accounts

            if len(names) != 3:
                print("Usage: mishmish brain rename claude_code OLD NEW")
                return 1
            email = brain_cli.identity(ws, names[0], names[1]).get("email")  # before a sign-out forgets it
            message, relogin = accounts.rename(ws, *names)
            brain_cli.forget_identities()
            print(message)
            if relogin:
                if not sys.stdin.isatty():
                    print(f"Sign in: {accounts.login_command(names[0], names[2])}")
                    return 1
                return _brain_login(ws, names[0], names[2], email)
        elif action == "list":
            for line in brain_cli.list_lines(ws):
                print(line)
        elif action == "accounts":
            for kind in names or ("codex", "claude_code"):
                print(f"{kind}:")
                for line in brain_cli.account_lines(ws, kind):
                    print(line)
        elif action == "model":
            if not names:
                print("Usage: mishmish brain model NAME [--everyday MODEL] [--strong MODEL] [--chat everyday|strong]")
                return 1
            print(brain_cli.set_models(ws, names[0], args.everyday, args.strong, args.chat))
        elif action == "checkins":
            if not names or names[0] not in ("on", "off"):
                print("Usage: mishmish brain checkins on|off")
                return 1
            print(brain_cli.set_checkins(ws, names[0] == "on"))
        elif action == "add":
            return _add_brain(ws, args)
        elif action == "remove":
            if not names:
                print("Usage: mishmish brain remove NAME [--account ACCOUNT]")
                return 1
            if args.account:
                from . import accounts

                if not sys.stdin.isatty() or not _yes(f"Delete account {args.account}, including its login?", default=False):
                    print("Nothing was changed.")
                    return 1
                print(accounts.remove(ws, names[0], args.account))
            else:
                print(brain_cli.remove(ws, names[0]))
        elif action in ("block", "unblock"):
            print(brain_cli.block(ws, names[0], action == "block") if names else f"Usage: mishmish brain {action} NAME")
        elif action in ("enable", "disable"):
            print(brain_cli.set_project_brain(ws, names[0], action == "enable") if names else
                  f"Usage: mishmish brain {action} NAME[@ACCOUNT]")
        elif action == "order":
            print(brain_cli.set_order(ws, names) if names else "Usage: mishmish brain order NAME NAME ...")
        elif action == "level":
            print(brain_cli.set_level(ws, names[0]) if names else f"Level: {brains.level(ws) or 'not set'}. "
                  "Choose: mishmish brain level everyday|strong|off")
        elif action == "chain":
            if not names:
                print(brain_cli.chain_text(ws))
            else:
                print(brain_cli.clear_chain(ws) if [n.lower() for n in names] == ["off"] else brain_cli.set_chain(ws, names))
        elif action == "login":
            return _brain_login(ws, names[0], args.account, args.email) if names else 1
        elif action in ("usage", "refresh"):
            from . import quota_refresh

            if action == "refresh":
                return 0 if quota_refresh.refresh(ws, print) else 1
            print(quota_refresh.chat_reply(ws, "show"))
        elif action == "doctor":
            for line in brain_cli.doctor_lines(ws):
                print(line)
            if args.prove:
                from .providers.claude_code import prove_lockdown

                print("Running the real Claude Code against a malicious test project. This uses a small amount of allowance.")
                ok, ran = prove_lockdown(ws)
                print(f"  {'✓ Nothing hostile ran' if ok else '✗ Not proven'}" + (f": {', '.join(ran)} ran" if ran else ""))
                return 0 if ok else 1
        elif action == "drill":
            print("This pretends your main brain died. Each backup gets one very small real message, which uses a little allowance.")
            return 0 if brain_cli.drill(ws) else 1
        elif action == "queue" and names[:1] == ["adopt"]:
            from . import legume

            print(legume.adopt(ws, names[1] if len(names) > 1 else ""))
        elif action == "queue":
            print(brain_cli.queue_text(ws, args.clear))
        elif action == "legume":
            if not names:
                print(brain_cli.legume_text(ws).replace("/legume", "mishmish brain legume").replace("/brain resume", "mishmish brain resume"))
                if not sys.stdin.isatty():
                    return 0
                choice = _ask("Which one? (a number or a model's name, Enter to leave it)", "")
                if not choice:
                    return 0
                names = [choice]
            install = _run_installer if sys.stdin.isatty() else None
            return brain_cli.choose_legume(ws, " ".join(names), print, lambda question: _yes(question, default=True),
                                           install=install)
        elif action == "resume":
            from . import legume

            print(legume.set_resume_mode(ws, names[0]) if names else
                  f"When a real brain is back, mishmish {legume.RESUME_WORDS[legume.resume_mode(ws)]}. "
                  "Change it with: mishmish brain resume ask|auto|off")
    except ValueError as e:
        print(f"✗ {e}")
        return 1
    return 0


def cmd_delegate(args) -> int:
    """Asking for it here counts as the approval."""
    from .channels.terminal import terminal_approver
    from .narrate import describe as describe_tool

    ws = _load(args)
    agent = _agent(ws)

    def on_event(event) -> None:
        if event.kind == "brain":
            print(event.data["text"], file=sys.stderr)
        elif event.kind == "tool_call":
            print(garden.dim(f"  ⚙ {garden.tool_verb(event.data['name'])[0]} · {describe_tool(event.data['name'], event.data.get('args'))}"), file=sys.stderr)

    approver = terminal_approver(agent, garden.Spinner("working")) if sys.stdin.isatty() else None
    print(agent.delegate_command(args.program, " ".join(args.task), "cli", "cli", on_event, approver))
    return 0


def cmd_mission(args) -> int:
    """Only starting or resuming needs a brain."""
    from . import mission_view
    from .work_service import WorkRequest

    ws, words = _load(args), " ".join(args.words)
    if args.action not in mission_view.RUNS:
        print(mission_view.command(ws, WorkRequest("status", ws.root, "cli", "cli", True), args.action, words))
        return 0

    def on_event(event) -> None:
        if event.kind == "brain":
            print(event.data["text"], file=sys.stderr)

    print(_agent(ws).mission_command(args.action, words, "cli", "cli", on_event))
    return 0


def cmd_watch(args) -> int:
    """Only a check that asks your brain needs one."""
    from . import watch_view
    from .work_service import WorkRequest

    ws, words = _load(args), " ".join(args.words)
    try:
        agent = _agent(ws) if args.action == "run" and words and watch_view.needs_brain(ws, words) else None
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print(watch_view.command(ws, WorkRequest("status", ws.root, "cli", "cli", True), args.action, words, agent))
    return 0


def cmd_work(args) -> int:
    """Looking needs no brain, so this works signed out too."""
    from . import work_view
    from .work_service import WorkRequest, WorkService

    ws = _load(args)
    request = WorkRequest(args.action, ws.root, "cli", "cli", True, task_id=args.id or "")
    try:
        if (args.action == "status") != bool(args.id):
            raise ValueError("Use: mishmish work list, or mishmish work status ID")
        result = WorkService(ws).view(request)
    except ValueError as error:
        print(f"✗ {error}", file=sys.stderr)
        return 1
    print(result.text())
    if args.action == "list":
        from . import mission_view
        from .missions import Missions

        missions = Missions(ws).listed(request)
        if missions:
            print(f"\nMissions (mishmish mission status ID):\n{mission_view.list_text(missions)}")
    if result.task:
        print(f"Next: {work_view.next_step(result.task)}")
    return 0


def cmd_help(args) -> int:
    print(help_topic(args.topic))
    return 0


class _Parser(argparse.ArgumentParser):
    """`naima --help` says `usage: naima …`, and its examples name naima too."""

    def format_help(self) -> str:
        return aliases.as_typed(super().format_help())

    def format_usage(self) -> str:
        return aliases.as_typed(super().format_usage())


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog=aliases.command(), description="A tiny agent that lives inside your project.")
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

    s = sub.add_parser("serve", help="run all enabled channels without a terminal, showing the model and what it's working on")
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

    s = sub.add_parser("brain", help="the chain of brains: show, mode, preset, why, results, price, use, add, remove, block, order, chain, login, usage, refresh, doctor, drill, queue, legume, resume")
    s.add_argument("action", nargs="?", default="show",
                   choices=("show", "mode", "use", "add", "remove", "block", "unblock", "enable", "disable", "order", "chain", "level", "login", "doctor",
                            "drill", "queue", "accounts", "model", "checkins", "list", "legume", "resume", "everywhere", "rename", "usage", "refresh",
                            "preset", "why", "results", "price"))
    s.add_argument("names", nargs="*", help="brain names, auto/ask/off for `mode`, a word for `preset`, NAME IN OUT for `price`, or adopt ID for `queue`")
    s.add_argument("--cap", type=float, metavar="DOLLARS", help="for `add`: monthly spending cap of a paid brain")
    s.add_argument("--model", help="for `add`: which model to use")
    s.add_argument("--account", help="which account to use")
    s.add_argument("--email", help="for `add --account` and `login`: fill in the Claude Code sign-in page with this address")
    s.add_argument("--project", action="store_true", help="for `use --account`: only this project's default")
    s.add_argument("--everyday", help="for `model`: the model for chat and check-ins")
    s.add_argument("--strong", help="for `model`: the model for delegated coding")
    s.add_argument("--chat", choices=("everyday", "strong"), help="for `model`: which one chat uses")
    s.add_argument("--prove", action="store_true", help="for `doctor`: test Claude Code against a malicious project (small real cost)")
    s.add_argument("--clear", action="store_true", help="for `queue`: remove what's queued")
    s.set_defaults(func=cmd_brain)

    s = sub.add_parser("delegate", help="start, inspect, or resume a coding task")
    from .work_view import COMMANDS as DELEGATE_COMMANDS

    s.add_argument("program", choices=("codex", "claude_code", *DELEGATE_COMMANDS, "once"))
    s.add_argument("task", nargs="*", help="task text or task ID, with an optional worker for resume")
    s.set_defaults(func=cmd_delegate)

    from .mission_view import ACTIONS as MISSION_ACTIONS

    s = sub.add_parser("mission", help="a goal with its tasks and limits: follow, approve, start, pause, stop or resume it")
    s.add_argument("action", nargs="?", default="list", choices=MISSION_ACTIONS)
    s.add_argument("words", nargs="*", help="a mission ID, then what that action needs (see: mishmish help brains)")
    s.set_defaults(func=cmd_mission)

    from .watch_view import ACTIONS as WATCH_ACTIONS

    s = sub.add_parser("watch", help="scheduled checks: list, approve, pause, resume, run or switch one off")
    s.add_argument("action", nargs="?", default="list", choices=WATCH_ACTIONS)
    s.add_argument("words", nargs="*", help="a check's ID from the list, or a JSON file for new (see: mishmish help watches)")
    s.set_defaults(func=cmd_watch)

    s = sub.add_parser("work", help="tracked coding tasks: list, or status ID")
    s.add_argument("action", nargs="?", default="list", choices=("list", "status"))
    s.add_argument("id", nargs="?", help="a task ID from the list")
    s.set_defaults(func=cmd_work)

    s = sub.add_parser("heartbeat", help="scheduled check-ins: show, --on/--off, --every MIN, --hours 08:00-22:00, --timezone NAME, --now")
    s.add_argument("--on", action="store_true", help="turn the heartbeat on")
    s.add_argument("--off", action="store_true", help="turn the heartbeat off")
    s.add_argument("--every", type=int, metavar="MIN", help="minutes between beats")
    s.add_argument("--hours", metavar="HH:MM-HH:MM", help="active hours ('all' for all day)")
    s.add_argument("--timezone", metavar="NAME", help="the timezone of those hours, like Europe/Paris ('computer' for this computer's)")
    s.add_argument("--now", action="store_true", help="run one beat right now")
    s.set_defaults(func=cmd_heartbeat)

    s = sub.add_parser("privacy", help="what is about you and whether git has it; keep it here: copy, use, restore NAME")
    s.add_argument("action", nargs="?", choices=("report", "copy", "use", "restore"))
    s.add_argument("name", nargs="?", help="USER.md, PREFERENCES.md or memory")
    s.add_argument("--set-aside", action="store_true", help="restore even if there is newer text; it is kept as a backup")
    s.set_defaults(func=cmd_privacy)

    s = sub.add_parser("owner", help="which chat accounts are you: review them, or link/unlink CHANNEL ID")
    s.add_argument("action", nargs="?", choices=("list", "link", "unlink"))
    s.add_argument("channel", nargs="?", choices=("telegram", "discord"))
    s.add_argument("id", nargs="?", help="the account's number, from the list")
    s.set_defaults(func=cmd_owner)

    from .permissions import PROFILES

    s = sub.add_parser("permissions", help="show or set local project permissions")
    s.add_argument("profile", nargs="?", choices=PROFILES)
    s.set_defaults(func=cmd_permissions)
    s = sub.add_parser("doctor", help="check project access and brain availability")
    s.set_defaults(func=cmd_permissions)
    s = sub.add_parser("safety", help="ask before acting: free | careful | strict (optionally per channel)")
    s.add_argument("mode", nargs="?", choices=("free", "careful", "strict", "default"))
    s.add_argument("--channel", choices=("terminal", "telegram", "discord", "dashboard", "heartbeat", "cli", "python-api"),
                   help="set the mode for one channel only ('default' removes it)")
    s.add_argument("--timeout", type=int, metavar="SECONDS", help="deny unanswered requests after this long")
    s.add_argument("--reach", choices=("project", "home", "everything"),
                   help="how far a chat may read: the project (default), your home folder minus common secret places, or the whole computer")
    s.add_argument("--codex-root", choices=("project", "workspace", "shell"),
                   help="Codex directory for local chat and ask only (shell follows shell.cwd)")
    s.add_argument("--codex-full-access", choices=("on", "off"),
                   help="ChatGPT/Codex: off (default) keeps its sandbox; on removes it, but only when safety is free")
    s.set_defaults(func=cmd_safety)

    s = sub.add_parser("rules", help="list or remove 'always allow' rules")
    s.add_argument("--remove", type=int, metavar="N")
    s.add_argument("--clear", action="store_true")
    s.set_defaults(func=cmd_rules)

    s = sub.add_parser("skills", help="skills your mishmish knows: list, show, new, install, share, grow, versions, off, remove")
    s.add_argument("action", nargs="?", choices=("list", "show", "new", "install", "share", "remove", "grow", "decline", "versions", "restore", "off", "on"),
                   default="list")
    s.add_argument("target", nargs="?", help="skill name, or for install: a folder, git URL or hive skill name, or for grow and decline: a lesson's id")
    s.add_argument("version", nargs="?", help="for `restore`: the version, for `grow`: the code of the text you read")
    s.add_argument("--description", help="for `new`: what it does and when to use it")
    s.add_argument("--force", action="store_true", help="for `install`: replace a skill with the same name")
    s.set_defaults(func=cmd_skills)

    from .knowledge import ACTIONS

    s = sub.add_parser("knowledge", help="what it knows, where it came from and who can read it: list, show, correct, forget, promote…")
    s.add_argument("action", nargs="?", choices=ACTIONS, default="list")
    s.add_argument("words", nargs="*", help="an id from the list, your new text, or words to search for")
    s.set_defaults(func=cmd_knowledge)

    s = sub.add_parser("experience", help="lessons learned and level: search, share, export, import, forget")
    s.add_argument("action", nargs="?", choices=("list", "search", "share", "export", "import", "forget", "review", "learn", "about", "unlearn",
                                                      "evidence", "worked", "failed"),
                   default="list")
    s.add_argument("ids", nargs="*", help="lesson ids, search words, or a file/folder. worked and failed take one id and, if you like, why")
    s.set_defaults(func=cmd_experience)

    s = sub.add_parser("dashboard", help="open the web dashboard (local, private link)")
    s.add_argument("--port", type=int)
    s.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    s.add_argument("--no-open", action="store_true", help="don't open a browser")
    s.add_argument("--channels", action="store_true", help="also run Telegram/Discord and the heartbeat")
    s.add_argument("--pick", action="store_true", help="open the last project, or a page to create one (what the double-click runs)")
    s.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("launcher", help="put something on your Desktop to double-click, so you never need the terminal")
    s.add_argument("--dir", help="where to put it (default: your Desktop)")
    s.set_defaults(func=cmd_launcher)

    s = sub.add_parser("whatsnew", help="what changed in mishmish, in plain language (--all: everything)")
    s.add_argument("--all", action="store_true", help="show every entry, not just what's new to you")
    s.set_defaults(func=cmd_whatsnew)

    s = sub.add_parser("update", help="get the newest release from GitHub (--check: only look, --main: the newest code, for testers)")
    s.add_argument("--check", action="store_true", help="only say whether a new version exists")
    s.add_argument("--force", action="store_true", help="reinstall even if already up to date")
    channel = s.add_mutually_exclusive_group()
    channel.add_argument("--stable", action="store_true", help="follow releases (the newest vX.Y.Z tag); what the installers do")
    channel.add_argument("--main", action="store_true", help="follow the newest code on main instead, for testers")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("mcp")  # internal: MCP server used by the Codex backend
    s.set_defaults(func=cmd_mcp)

    s = sub.add_parser("reset", help="clear conversation sessions")
    s.add_argument("--rebirth", action="store_true", help="also restore BOOTSTRAP.md")
    s.set_defaults(func=cmd_reset)

    s = sub.add_parser("garden", help="all your projects: what needs you, what is at work, what is quiet")
    s.add_argument("action", nargs="?", choices=("list", "moved", "separate", "hide", "show"), default="list",
                   help="moved | separate: say what the folder you are in is, after it was moved or copied. hide | show: a project in the list")
    s.add_argument("id", nargs="?", help="for hide and show: the ID next to the project")
    s.set_defaults(func=cmd_garden)

    s = sub.add_parser("share", help="one lesson, skill or job from this project to another one, or to the hive. It shows it first")
    s.add_argument("action", nargs="?", choices=("list", "send", "assign", "result", "open", "close"), default="list",
                   help="send ID | assign WHAT TO DO | result RECEIPT | open or close the way to another project")
    s.add_argument("what", nargs="*", help="the lesson or skill to send, the job in words, or the receipt")
    s.add_argument("--to", metavar="ID", help="the other project (see: mishmish share), or hive")
    s.add_argument("--code", help="do exactly what was shown")
    s.add_argument("--title", help="send a lesson under this title")
    s.add_argument("--text", help="send these words instead of the lesson's own")
    s.add_argument("--conflict", choices=("both", "replace"), help="when something has that name there")
    s.add_argument("--program", choices=("codex", "claude_code"), default="codex", help="who does the job")
    s.add_argument("--read-only", action="store_true", help="the job only reads")
    s.add_argument("--check", action="append", metavar="COMMAND", help="what must pass there before the job counts as done")
    s.set_defaults(func=cmd_share)

    s = sub.add_parser("alias", help="other names to type: `mishmish alias add mm`, or `add NAME --project` to open this project from anywhere")
    s.add_argument("action", nargs="?", choices=("list", "add", "remove"), default="list")
    s.add_argument("name", nargs="?", help="the name you'll type, like mm or naima")
    s.add_argument("--project", nargs="?", const="", metavar="FOLDER",
                   help="for `add`: the name opens this project (or the one in FOLDER) from any folder")
    s.add_argument("--all", action="store_true", help="for `remove`: remove every alias (before uninstalling mishmish)")
    s.set_defaults(func=cmd_alias)

    s = sub.add_parser("voice", help="voice messages: status, setup, transcribe FILE, listen, model, language, engine, on/off, remove")
    s.add_argument("action", nargs="?", choices=("status", "setup", "transcribe", "listen", "model", "language", "device",
                                                 "engine", "on", "off", "remove"), default="status")
    s.add_argument("value", nargs="*", help="a file to transcribe, the setting's new value (e.g. `model base`), "
                                            "or what to remove: models | all")
    s.set_defaults(func=cmd_voice)
    return p


def main(argv: list[str] | None = None) -> int:
    name = aliases.invoked() if argv is None else aliases.MAIN  # how you started it: mishmish, minion, or an alias
    aliases.use(name)
    args = build_parser().parse_args(argv)
    if args.command is None:
        print(help_topic(None))
        return 0
    from .delegate import is_helper

    if is_helper() and args.command not in ("mcp", "help", "status"):
        # A helper's shell could otherwise reach delegation, sharing or settings by calling this program.
        print(f"{name}: a helper can't run this command.", file=sys.stderr)
        return 1
    project = aliases.project_of(name)
    if project and args.home is None:
        problem = aliases.missing_project(name)
        if problem and args.command not in ("help", "alias", "update", "whatsnew"):
            print(f"{name}: {problem}", file=sys.stderr)
            return 1
        if not problem:
            args.home = project  # a project alias always means its own project, wherever you are
    try:
        return args.func(args) or 0
    except WorkspaceError as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
