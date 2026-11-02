"""Chat with your mishmish in the terminal, with the flower spinner and garden talk."""

from __future__ import annotations

import getpass
import json
import sys
import time

from .. import garden, tools
from ..agent import Agent, Event
from ..help import topic as help_topic

WAKE_UP_MESSAGE = "(You have just been brought to life for the first time. Follow BOOTSTRAP.md.)"
SESSION = "terminal"
CELEBRATE_AFTER = 8.0  # seconds: longer turns end with a little "in full bloom" line


def _short(value, limit: int = 120) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " ⏎ ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _args_preview(args: dict) -> str:
    for key in ("command", "path", "url", "query", "channel", "files"):
        if args.get(key):
            return _short(args[key])
    return _short(args) if args else ""


def _mishmish_prefix(agent: Agent) -> str:
    ws = agent.ws
    return garden.paint(f"{ws.emoji} {ws.name} ›", "sky", bold=True)


def _you_prompt() -> str:
    return garden.bold("you ›") + " "


def _is_refusal(content: str) -> bool:
    """Approval refusals are already shown by the prompt: don't show them again as an error."""
    return content.startswith(("Your human did not approve", "Nobody can approve"))


def terminal_approver(agent: Agent, spinner: "garden.Spinner", ask=None):
    """Ask before acting, in the terminal: y / n / a(lways). The terminal waits for you (no timeout)."""
    from .. import safety

    def approve(request: "safety.ApprovalRequest") -> str:
        with spinner.paused():
            print(f"\n  {garden.paint('✋', 'marigold')} {garden.bold(request.headline(agent.ws.name))}")
            print(f"     {garden.bold(request.detail)}")
            while True:
                try:
                    answer = (ask or input)(f"  Allow? [y]es · [n]o · [a]lways allow {request.always_label} › ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    answer = "n"
                if answer in ("y", "yes"):
                    return safety.ALLOW
                if answer in ("a", "always"):
                    print(garden.dim(f"  ♾️  saved: {safety.describe_rule(request.rule)} (see `mishmish rules`)"))
                    return safety.ALWAYS
                if answer in ("n", "no", ""):
                    print(garden.dim("  🚫 not allowed: the mishmish will explain or find another way"))
                    return safety.DENY
                print(garden.dim("  Please answer y, n or a."))

    return approve


def _turn(agent: Agent, text: str, mood: str = "working") -> None:
    spinner = garden.Spinner(mood).start()

    def on_event(event: Event) -> None:
        if event.kind == "tool_call":
            verb, glyph, color = garden.tool_verb(event.data["name"])
            spinner.set_mood("working")
            spinner.print_above(
                f"  {garden.paint(glyph, color)} {garden.dim(f'{verb:<26}')} "
                f"{event.data['name']} {garden.dim(_args_preview(event.data.get('args') or {}))}"
            )
        elif event.kind == "tool_result" and event.data.get("is_error") and not _is_refusal(event.data["content"]):
            label = garden.paint(f"{garden.pun('oops'):<26}", "poppy")
            spinner.print_above(f"  {garden.paint('✗', 'poppy')} {label} {garden.dim(_short(event.data['content']))}")
        elif event.kind == "text" and event.data.get("text"):
            spinner.print_above(f"\n{_mishmish_prefix(agent)} {event.data['text']}\n")

    started = time.monotonic()
    try:
        agent.run(text, session_id=SESSION, channel="terminal", on_event=on_event,
                  approver=terminal_approver(agent, spinner))
        _start_new_channels(agent)
    except KeyboardInterrupt:
        spinner.stop()
        print(garden.dim("  (interrupted: the garden will wait)"))
        return
    except Exception as e:  # API/network errors shouldn't kill the REPL
        spinner.stop()
        print(f"  {garden.paint('✗', 'poppy')} {garden.paint(garden.pun('oops'), 'poppy', bold=True)} "
              f"{type(e).__name__}: {e}")
        return
    spinner.stop()
    elapsed = time.monotonic() - started
    if elapsed >= CELEBRATE_AFTER:
        print(f"  {garden.paint('❁', 'sunflower')} {garden.paint(garden.pun('done'), 'leaf', bold=True)} "
              f"{garden.dim(f'· done in {int(elapsed)}s')}\n")


def _start_new_channels(agent: Agent) -> None:
    """Start channels the mishmish enabled during the turn (possibly from another process, e.g. Codex's MCP)."""
    from .manager import MANAGER

    if MANAGER.agent is agent:
        agent.ws.reload()
        MANAGER.start_enabled()


def _show_beat(agent: Agent, result, quiet_ok: bool = True) -> None:
    if result.status == "alert":
        sent = f" · sent via {', '.join(result.delivered_to)}" if result.delivered_to else ""
        print(f"\n  {garden.paint('❀', 'sunflower')} {garden.dim('heartbeat' + sent)}\n"
              f"{_mishmish_prefix(agent)} {result.message}\n")
    elif result.status == "error":
        print(f"\n  {garden.paint('✗', 'poppy')} {garden.dim('heartbeat failed: ' + result.message)}")
    elif not quiet_ok:
        print(f"  {garden.paint('✿', 'leaf')} {garden.dim(f'heartbeat: all quiet ({result.message})')}")


def _start_heartbeat(agent: Agent):
    """Beats in the background while the terminal is open; only alerts and errors are shown."""
    if not agent.ws.config["heartbeat"].get("enabled"):
        return None
    from ..heartbeat import Heartbeat

    def on_result(result) -> None:
        _show_beat(agent, result)
        if result.status in ("alert", "error"):
            print(_you_prompt(), end="", flush=True)  # re-show the prompt we interrupted

    return Heartbeat(agent, on_result=on_result).start()


def _channels_line(agent: Agent) -> str:
    from .manager import MANAGER, channel_status

    parts = []
    for name, st in channel_status(agent.ws, MANAGER).items():
        if st["enabled"]:
            parts.append(f"{name}: {'on' if st['running'] else 'ready'}")
    return " · ".join(parts)


def run_terminal(agent: Agent) -> None:
    ws = agent.ws
    if sys.stdin.isatty():
        tools.SECRET_PROMPT = getpass.getpass  # lets setup_channel ask for tokens without them entering the chat

    details = " · ".join(filter(None, [
        f"{ws.config['provider']}/{ws.config['model'] or 'default'}", _channels_line(agent),
        f"heartbeat: {ws.config['heartbeat'].get('every_minutes', 30)} min" if ws.config["heartbeat"].get("enabled") else "",
        "/help",
    ]))
    if ws.is_bootstrapping and not agent.sessions.exists(SESSION):
        print(garden.banner("A new mishmish", details))
        print()
        _turn(agent, WAKE_UP_MESSAGE, mood="waking")
    else:
        print(garden.banner(ws.name, details))
        print(garden.dim(f"  {garden.pun('idle')}\n"))
    _start_heartbeat(agent)

    while True:
        try:
            text = input(_you_prompt()).strip()
        except (EOFError, KeyboardInterrupt):
            print(garden.dim(f"\n  {ws.name} goes back to soaking up the sun. Bye!"))
            return
        if not text:
            continue
        if text in ("/exit", "/quit"):
            print(garden.dim(f"  {ws.name} goes back to soaking up the sun. Bye!"))
            return
        if text == "/help" or text.startswith("/help "):
            print(help_topic(text[5:].strip() or "chat"))
            print(garden.dim("More: /help start | commands | channels | heartbeat | safety | git | memory | config | tools | security | troubleshooting"))
            continue
        if text == "/heartbeat":
            from ..heartbeat import beat

            spinner = garden.Spinner("working").start()
            result = beat(agent, force=True, approver=terminal_approver(agent, spinner))
            spinner.stop()
            _show_beat(agent, result, quiet_ok=False)
            continue
        if text == "/new":
            agent.reset(SESSION)
            print(f"  {garden.paint('⸙', 'leaf')} {garden.dim('Fresh soil: new conversation (memories kept).')}")
            continue
        if text == "/status":
            from .manager import MANAGER, channel_status

            print(f"{ws.emoji} {ws.name} · {ws.config['provider']}/{ws.config['model'] or 'default'} · {ws.root}")
            for name, st in channel_status(ws, MANAGER).items():
                print(f"  {name}: {'running' if st['running'] else 'enabled' if st['enabled'] else 'off'}"
                      f"{', paired' if st['paired_user_ids'] else ''}")
            from ..heartbeat import describe

            print(f"  heartbeat: {describe(ws)}")
            continue
        _turn(agent, text)
