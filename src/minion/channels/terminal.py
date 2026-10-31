"""Chat with your minion in the terminal."""

from __future__ import annotations

import getpass
import json
import sys

from .. import tools
from ..agent import Agent, Event
from ..help import topic as help_topic

DIM, BOLD, RED, CYAN, RESET = "\033[2m", "\033[1m", "\033[31m", "\033[36m", "\033[0m"
if not sys.stdout.isatty():
    DIM = BOLD = RED = CYAN = RESET = ""

WAKE_UP_MESSAGE = "(You have just been brought to life for the first time. Follow BOOTSTRAP.md.)"
SESSION = "terminal"



def _short(value, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " ⏎ ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _print_event(agent: Agent, event: Event) -> None:
    if event.kind == "tool_call":
        print(f"{DIM}  ⚙ {event.data['name']} {_short(event.data['args'])}{RESET}")
    elif event.kind == "tool_result" and event.data["is_error"]:
        print(f"{DIM}{RED}  ✗ {_short(event.data['content'])}{RESET}")
    elif event.kind == "text" and event.data.get("text"):
        ws = agent.ws
        print(f"\n{BOLD}{CYAN}{ws.emoji} {ws.name}{RESET} › {event.data['text']}\n")


def _start_new_channels(agent: Agent) -> None:
    """Start channels the minion enabled during the turn (possibly from another process, e.g. Codex's MCP)."""
    from .manager import MANAGER

    if MANAGER.agent is agent:
        agent.ws.reload()
        MANAGER.start_enabled()


def _turn(agent: Agent, text: str) -> None:
    try:
        agent.run(text, session_id=SESSION, channel="terminal", on_event=lambda e: _print_event(agent, e))
        _start_new_channels(agent)
    except KeyboardInterrupt:
        print(f"{DIM}(interrupted){RESET}")
    except Exception as e:  # API/network errors shouldn't kill the REPL
        print(f"{RED}error: {type(e).__name__}: {e}{RESET}")


def run_terminal(agent: Agent) -> None:
    ws = agent.ws
    if sys.stdin.isatty():
        tools.SECRET_PROMPT = getpass.getpass  # lets setup_channel ask for tokens without them entering the chat
    print(f"{DIM}minion workspace: {ws.root}  ·  {ws.config['provider']}/{ws.config['model'] or 'default'}  ·  /help for commands{RESET}")

    if ws.is_bootstrapping and not agent.sessions.exists(SESSION):
        print(f"{DIM}A new minion is waking up…{RESET}")
        _turn(agent, WAKE_UP_MESSAGE)

    while True:
        try:
            text = input(f"{BOLD}you{RESET} › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        if text in ("/exit", "/quit"):
            return
        if text == "/help" or text.startswith("/help "):
            print(help_topic(text[5:].strip() or "chat"))
            print(f"{DIM}More: /help start | commands | channels | memory | config | tools | security | troubleshooting{RESET}")
            continue
        if text == "/new":
            agent.reset(SESSION)
            print(f"{DIM}(fresh conversation){RESET}")
            continue
        if text == "/status":
            from .manager import MANAGER, channel_status

            print(f"{ws.name} · {ws.config['provider']}/{ws.config['model'] or 'default'} · {ws.root}")
            for name, st in channel_status(ws, MANAGER).items():
                print(f"  {name}: {'running' if st['running'] else 'enabled' if st['enabled'] else 'off'}"
                      f"{', paired' if st['paired_user_ids'] else ''}")
            continue
        _turn(agent, text)
