"""`minion` command line."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .help import topic as help_topic
from .workspace import DEFAULT_MODELS, WORKSPACE_DIRNAME, Workspace, WorkspaceError

PROVIDERS = ("anthropic", "openai")


def _ask(prompt: str, default: str | None = None, secret: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    reader = getpass.getpass if secret else input
    value = reader(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def _choose_provider(default: str = "anthropic") -> str:
    while True:
        value = _ask("Model provider (anthropic / openai)", default).lower()
        if value in PROVIDERS:
            return value
        print("  Please type 'anthropic' or 'openai'.")


def _auth_flow(ws: Workspace, provider: str | None = None) -> None:
    provider = provider or _choose_provider(ws.config["provider"])
    model_default = ws.config["model"] if provider == ws.config["provider"] else DEFAULT_MODELS[provider]
    model = _ask("Model", model_default)
    updates: dict = {"provider": provider, "model": model}

    if provider == "anthropic":
        key = _ask("Anthropic API key (sk-ant-..., blank to keep current)", secret=True)
        if key:
            ws.save_credentials(anthropic_api_key=key)
    else:
        base_url = _ask("OpenAI-compatible base URL (blank for api.openai.com)", ws.config["openai"].get("base_url") or "")
        updates["openai"] = {"base_url": base_url or None}
        key = _ask("OpenAI API key (sk-..., blank to keep current)", secret=True)
        if key:
            ws.save_credentials(openai_api_key=key)
    ws.save_config(updates)
    print(f"Saved. Credentials live in {ws.root / 'credentials.json'} (env vars override them).")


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
        print(f"  Open {info['link']} and press Start once the minion is running.")
    else:
        print(f"  Add it to a server: {info['invite_url']}\n  Then DM it or @mention it once the minion is running.")
    if info["pairing"]:
        print("  Pairing is on: the first person to message the bot becomes its only allowed user.")
    print("  It starts automatically with `minion chat` or `minion serve`.")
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
    print(f"👾 A minion egg was laid in {ws.root}")
    hatch = "minion chat" + (f" --home {ws.root}" if args.dir else "")
    if args.no_auth or not sys.stdin.isatty():
        print(f"\nNext: `minion auth` to add an API key, then `{hatch}`.")
        return 0
    print("\nFirst, let's connect it to a model.")
    _auth_flow(ws, provider)
    print("\nYour minion will take it from here: it will choose a name with you and help you connect "
          "Telegram or Discord.")
    if not _ask("Wake it up now? [Y/n]").lower().startswith("n"):
        args.home = str(ws.root)
        args.no_channels = False
        return cmd_chat(args)
    print(f"\nWake it up later with:  {hatch}")
    return 0


def _load(args) -> Workspace:
    return Workspace.load(args.home)


def cmd_auth(args) -> int:
    _auth_flow(_load(args), args.provider)
    return 0


def _agent(ws: Workspace):
    from .agent import Agent

    return Agent(ws)


def cmd_chat(args) -> int:
    from .channels.manager import MANAGER
    from .channels.terminal import run_terminal

    ws = _load(args)
    agent = _agent(ws)
    MANAGER.attach(agent)  # lets the minion start channels it sets up during the conversation
    if not getattr(args, "no_channels", False):
        MANAGER.start_enabled()
    run_terminal(agent)
    return 0


def cmd_serve(args) -> int:
    """Run every enabled channel without a terminal REPL (e.g. on a server)."""
    import time

    from .channels.manager import MANAGER

    ws = _load(args)
    MANAGER.attach(_agent(ws))
    started = MANAGER.start_enabled()
    if not started:
        print("No channels enabled. Run `minion setup telegram` or `minion setup discord` first.")
        return 1
    print(f"{ws.name} is serving on: {', '.join(started)} (Ctrl-C to stop)")
    while any(MANAGER.is_running(name) for name in started):
        time.sleep(1)
    return 1


def cmd_telegram(args) -> int:
    from .channels.telegram_bot import run_telegram

    ws = _load(args)
    token = ws.credential("telegram_bot_token")
    if not token:
        print("No Telegram bot token. Run `minion setup telegram` or set TELEGRAM_BOT_TOKEN.")
        return 1
    run_telegram(_agent(ws), token)
    return 0


def cmd_setup(args) -> int:
    return _setup_channel_flow(_load(args), args.channel)


def cmd_discord(args) -> int:
    from .channels.discord_bot import run_discord

    ws = _load(args)
    token = ws.credential("discord_bot_token")
    if not token:
        print("No Discord bot token. Run `minion setup discord` or set DISCORD_BOT_TOKEN.")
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

    creds = {name: bool(ws.credential(name)) for name in ("anthropic_api_key", "openai_api_key")}
    print(f"name:       {ws.emoji} {ws.name}{'  (not born yet: BOOTSTRAP.md pending)' if ws.is_bootstrapping else ''}")
    print(f"workspace:  {ws.root}")
    print(f"provider:   {ws.config['provider']} / {ws.config['model']}")
    print("credentials: " + ", ".join(f"{k}={'set' if v else '-'}" for k, v in creds.items()))
    for name, st in channel_status(ws).items():
        state = "enabled" if st["enabled"] else ("token set" if st["token_set"] else "not set up")
        if st["paired_user_ids"]:
            state += f", paired with {st['paired_user_ids']}"
        elif st["waiting_for_pairing"] and st["enabled"]:
            state += ", waiting for pairing"
        print(f"{name + ':':<12}{state}")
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
        print("Sessions cleared and BOOTSTRAP.md restored: the minion will be reborn on next chat.")
    else:
        print("All conversation sessions cleared (memory files kept).")
    return 0


def cmd_help(args) -> int:
    print(help_topic(args.topic))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="minion", description="A tiny agent that lives inside your project.")
    p.add_argument("--home", help="workspace folder (default: nearest .minion/ or $MINION_HOME)")
    sub = p.add_subparsers(dest="command")

    s = sub.add_parser("init", help="create a new minion workspace (./.minion by default)")
    s.add_argument("--dir", help="where to create the workspace")
    s.add_argument("--provider", choices=PROVIDERS)
    s.add_argument("--model")
    s.add_argument("--no-auth", action="store_true", help="skip the interactive credential setup")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("auth", help="set the model provider and API key")
    s.add_argument("--provider", choices=PROVIDERS)
    s.set_defaults(func=cmd_auth)

    s = sub.add_parser("chat", help="talk to your minion in the terminal (enabled channels run alongside)")
    s.add_argument("--no-channels", action="store_true", help="don't start Telegram/Discord")
    s.set_defaults(func=cmd_chat)

    s = sub.add_parser("setup", help="connect a chat channel (or let your minion guide you in `minion chat`)")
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

    s = sub.add_parser("status", help="show the minion's identity, provider and credentials")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("config", help="show or set config values, e.g. `minion config anthropic.effort xhigh`")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.set_defaults(func=cmd_config)

    s = sub.add_parser("help", help="guides: start, commands, chat, channels, memory, config, tools, security, troubleshooting")
    s.add_argument("topic", nargs="?")
    s.set_defaults(func=cmd_help)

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
        print(f"minion: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
