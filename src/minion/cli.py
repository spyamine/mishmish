"""`minion` command line."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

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

    print("\nDiscord (optional, press Enter to skip):")
    token = _ask("  Bot token, for two-way chat", secret=True)
    if token:
        ws.save_credentials(discord_bot_token=token)
    hook = _ask("  Webhook URL, for notifications the minion sends you", secret=True)
    if hook:
        ws.save_credentials(discord_webhook_url=hook)
    if token:
        ids = _ask("  Your Discord user id(s) the minion should obey, comma-separated (blank = anyone)")
        chans = _ask("  Channel id(s) where it answers every message, comma-separated (blank = mentions/DMs only)")
        ws.save_config({
            "discord": {
                "allowed_user_ids": [int(x) for x in ids.replace(" ", "").split(",") if x],
                "channel_ids": [int(x) for x in chans.replace(" ", "").split(",") if x],
            }
        })
    print(f"\nSaved. Credentials live in {ws.root / 'credentials.json'} (env vars override them).")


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
    if not args.no_auth and sys.stdin.isatty():
        print("\nLet's connect it to a model.")
        _auth_flow(ws, provider)
    print("\nHatch it with:  minion chat" + (f" --home {ws.root}" if args.dir else ""))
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
    from .channels.terminal import run_terminal

    ws = _load(args)
    agent = _agent(ws)
    if args.discord:
        token = ws.credential("discord_bot_token")
        if not token:
            print("No Discord bot token. Run `minion auth` or set DISCORD_BOT_TOKEN.")
            return 1
        from .channels.discord_bot import start_discord_in_background

        start_discord_in_background(agent, token)
    run_terminal(agent)
    return 0


def cmd_discord(args) -> int:
    from .channels.discord_bot import run_discord

    ws = _load(args)
    token = ws.credential("discord_bot_token")
    if not token:
        print("No Discord bot token. Run `minion auth` or set DISCORD_BOT_TOKEN.")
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
    creds = {name: bool(ws.credential(name)) for name in
             ("anthropic_api_key", "openai_api_key", "discord_bot_token", "discord_webhook_url")}
    print(f"name:       {ws.emoji} {ws.name}{'  (not born yet: BOOTSTRAP.md pending)' if ws.is_bootstrapping else ''}")
    print(f"workspace:  {ws.root}")
    print(f"provider:   {ws.config['provider']} / {ws.config['model']}")
    print("credentials: " + ", ".join(f"{k}={'set' if v else '-'}" for k, v in creds.items()))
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="minion", description="A tiny agent that lives inside your project.")
    p.add_argument("--home", help="workspace folder (default: nearest .minion/ or $MINION_HOME)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="create a new minion workspace (./.minion by default)")
    s.add_argument("--dir", help="where to create the workspace")
    s.add_argument("--provider", choices=PROVIDERS)
    s.add_argument("--model")
    s.add_argument("--no-auth", action="store_true", help="skip the interactive credential setup")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("auth", help="set the model provider, API key and Discord credentials")
    s.add_argument("--provider", choices=PROVIDERS)
    s.set_defaults(func=cmd_auth)

    s = sub.add_parser("chat", help="talk to your minion in the terminal")
    s.add_argument("--discord", action="store_true", help="also connect the Discord bot while chatting")
    s.set_defaults(func=cmd_chat)

    s = sub.add_parser("discord", help="run your minion as a Discord bot")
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

    s = sub.add_parser("reset", help="clear conversation sessions")
    s.add_argument("--rebirth", action="store_true", help="also restore BOOTSTRAP.md")
    s.set_defaults(func=cmd_reset)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except WorkspaceError as e:
        print(f"minion: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
