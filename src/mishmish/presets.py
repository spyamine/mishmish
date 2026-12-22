"""One word for how brains are chosen: auto, best, economy or private. With none, everything is as it was.

First what may not answer is left out (consent, blocks, accounts, Private), then the rest is ranked. A preset never adds a brain
or an account, and it never moves what you placed yourself: your list, your order, the brain you put first. Unless brains may
switch by themselves, the first brain stays first too.

- **auto**: the usual order, which already puts the account with the most allowance left first among the backups.
- **best**: the strong model of each brain. The usual order, with models on this computer after the others.
- **economy**: the everyday model of each brain, for delegated work too unless you chose a strong one. What costs nothing more
  comes first: a model on this computer, then subscriptions, then paid brains by their price. One without a price you gave
  comes last.
- **private**: only a model that runs on this computer. Nothing else is asked anything: not for chat, helpers, missions, learning
  or voice messages. `refusal` is asked wherever a brain is made, so a list, a preference or a button can't go around it.

What is said while private is on is marked in the chat's record, and no brain is given it later (handoff.py).
"""

from __future__ import annotations

import ipaddress
import re
import urllib.request
from contextlib import contextmanager
from urllib.parse import urlsplit

from . import brain_record, brains
from .brains import BrainSpec
from .workspace import Workspace

AUTO, BEST, ECONOMY, PRIVATE = "auto", "best", "economy", "private"
PRESETS = (AUTO, BEST, ECONOMY, PRIVATE)
WORDS = {
    AUTO: "The usual order: your first brain, then whichever account has the most allowance left.",
    BEST: "The strong model of each brain. Models on this computer come after the others.",
    ECONOMY: "The everyday model of each brain, and what costs nothing more first.",
    PRIVATE: "Only a model on this computer thinks. Chats, helpers, learning and voice messages go to no other brain.",
}
STAYS = ("What this doesn't cover: messages you send through Telegram or Discord still pass through them, and a web page it opens or a "
         "command you allow can still use the network. Notes and lessons it saves are ordinary ones afterwards.")
_CLOUD_MODEL = re.compile(r"[:-]cloud$", re.I)


class NotPrivate(PermissionError):
    """Private is on, and this would think somewhere else."""


@contextmanager
def whole_turn(ws: Workspace):
    """A message sent while Private was on stays private to its end, also when you turn it off meanwhile: on this thread it is still on."""
    from .tools import RUNTIME

    before = getattr(RUNTIME, "private_turn", None)
    RUNTIME.private_turn = ws.root if private_now(ws) else None
    try:
        yield
    finally:
        RUNTIME.private_turn = before


def chosen(ws: Workspace) -> str | None:
    from .tools import RUNTIME

    if getattr(RUNTIME, "private_turn", None) == ws.root:
        return PRIVATE
    value = brains.settings(ws).get("preset")
    if value is None or value == "off":
        return None
    return value if isinstance(value, str) and value in PRESETS else PRIVATE  # it says something nobody can read: rather too careful


def private(ws: Workspace) -> bool:
    return chosen(ws) == PRIVATE


def private_now(ws: Workspace) -> bool:
    """The same from the disk: something that runs for an hour must notice that you turned it on."""
    return private(Workspace(ws.root))


def level(ws: Workspace, kind: str) -> str | None:
    """The model level a preset stands for. Your own choices come first, and another company's server has its own model names."""
    if kind == "openai" and ws.config["openai"].get("base_url"):
        return None
    return {BEST: "strong", ECONOMY: "everyday"}.get(chosen(ws) or "")


# ----------------------------------------------------------------------------- private
def address_problem(ws: Workspace) -> str | None:
    """Why the Ollama address can't be taken for this computer, or None."""
    try:
        parts = urlsplit(brains.ollama_url(ws))
        host = parts.hostname or ""
        here = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = False
    if not here:
        return "its address isn't on this computer"
    proxies = urllib.request.getproxies()
    if (proxies.get(parts.scheme) or proxies.get("all")) and not urllib.request.proxy_bypass(host):
        return "a proxy stands between mishmish and the model (add 127.0.0.1 and localhost to NO_PROXY)"
    return None


def refusal(ws: Workspace, spec: BrainSpec, ask: bool = False) -> str | None:
    """Why this brain may not think while Private is on, or None. `ask`: also ask Ollama where the model runs. No answer is a no."""
    return outside(ws, spec, ask) if private(ws) else None


def outside(ws: Workspace, spec: BrainSpec, ask: bool = False) -> str | None:
    """Why this brain can't be taken for one on this computer, whatever the preset."""
    if not spec.is_local:
        return "kept out by Private, because it thinks outside this computer"
    problem = address_problem(ws)
    if problem:
        return f"kept out by Private, because {problem}"
    if spec.model and _CLOUD_MODEL.search(spec.model):
        return "kept out by Private, because this model runs on Ollama's servers"
    if ask:
        from .legume import full_name, legume_model, models_here

        here = models_here(ws)
        if here is None:
            return "kept out by Private, because Ollama didn't say where its models run"
        model = spec.model or (legume_model(ws, spec) if spec.role == "legume" else None)
        if not model or full_name(model) not in here:
            return "kept out by Private, because Ollama doesn't list its model as one that runs on this computer"
    return None


def check(ws: Workspace, spec: BrainSpec) -> None:
    """Raises where a brain is about to be made. The last word: whatever chose it, and however long ago."""
    reason = refusal(Workspace(ws.root), spec, ask=True)
    if reason:
        raise NotPrivate(f"{spec.label} is {reason}. To change that: mishmish brain preset off")


# ----------------------------------------------------------------------------- the order
def price(ws: Workspace, kind: str) -> float | None:
    """Dollars for a million tokens in and a million out, as you gave them. None: unknown, which isn't the same as nothing."""
    items = brains.settings(ws).get("items")
    item = items.get(kind) if isinstance(items, dict) else None
    given = item.get("price") if isinstance(item, dict) else None
    if not isinstance(given, dict):
        return None
    parts = [given.get("input"), given.get("output")]
    return float(sum(parts)) if all(isinstance(p, (int, float)) and not isinstance(p, bool) and p >= 0 for p in parts) else None


def placed_by_you(ws: Workspace) -> bool:
    """You said in which order: a preset then only leaves out, and never moves."""
    return bool(brains.chain_setting(ws) or brains._list(ws, "project_order") or len(brains._order(ws)) > 1)


def _rank(ws: Workspace, preset: str, spec: BrainSpec) -> tuple:
    if preset == BEST:
        return (spec.is_local,)
    if spec.is_local:
        return (0, 0.0)
    if spec.kind in brains.PROGRAMS:
        return (1, 0.0)
    cost = price(ws, spec.kind)
    return (3, 0.0) if cost is None else (2, cost)


def stays_first(ws: Workspace, first: BrainSpec) -> str | None:
    """Why a preset doesn't move your first brain, or None when it may."""
    if brains.effective_mode(ws) != "auto":
        return "brains don't switch by themselves (mishmish brain mode auto)"
    return "you put it there" if brains.settings(ws).get("prefer") in (first.name, first.project_entry) else None


def _ranked(ws: Workspace, preset: str, chain: list[BrainSpec]) -> tuple[list[BrainSpec], list[BrainSpec]]:
    """(what stays in front, the rest as the preset has it). Only the rest can still move because of earlier work."""
    head, rest = ([chain[0]], chain[1:]) if stays_first(ws, chain[0]) else ([], chain)
    if preset != AUTO:  # the caretaker can't work on the project, so it stays last whatever it costs
        rest = sorted(rest, key=lambda s: (s.role == "legume", *_rank(ws, preset, s)))
    return head, rest


def moved_by_results(ws: Workspace) -> tuple[BrainSpec, str] | None:
    """The brain that has another place because of how it did here, and why. None: that changed nothing."""
    preset, chain = chosen(ws), brains.usual_chain(ws)
    if not chain or preset not in (AUTO, BEST) or not brain_record.in_use(ws) or placed_by_you(ws):
        return None
    rest = _ranked(ws, preset, chain)[1]
    found = brain_record.better(ws, rest)
    return None if found is None or found[0] is brain_record.first_program(rest) else found


def arrange(ws: Workspace, chain: list[BrainSpec]) -> list[BrainSpec]:
    """The same brains, fewer or in another order. Ties keep the usual order, so the same settings always give the same answer."""
    preset = chosen(ws)
    if preset is None or not chain:
        return chain
    if preset == PRIVATE:
        return [s for s in chain if refusal(ws, s) is None]
    if placed_by_you(ws) or preset == AUTO and not brain_record.in_use(ws):
        return chain
    head, rest = _ranked(ws, preset, chain)
    return head + (brain_record.arrange(ws, rest) if preset in (AUTO, BEST) else rest)


# ----------------------------------------------------------------------------- in words
def nobody(ws: Workspace, failure: str | None = None) -> str:
    """Why nothing answers while Private is on, for the reply you get instead. `failure`: what went wrong with the last one asked."""
    from . import legume

    kept, ready = [s for s in brains.usual_chain(ws) if s.is_local], False
    if not kept:
        what = "Your list has no model that runs on this computer." if brains.chain_setting(ws) else "No model on this computer is set up."
    else:
        states = {}
        for spec in kept:
            state = legume.health(ws, spec)
            reason = refusal(ws, spec, ask=True) or (None if state.ok else brains.describe_health(spec, state))
            ready = ready or reason is None
            states[spec.label] = reason or "set up, but it didn't answer"
        what = " ".join(f"{label}: {state}." for label, state in states.items())
    if failure:
        what += f" Last error: {failure[:300].rstrip('.')}."
    fix = "Make sure Ollama is running and try again" if ready else "Set one up with `mishmish brain add legume`"
    return (f"🔒 Private is on and no model on this computer can answer, so nothing was sent anywhere. {what} "
            f"{fix}, or allow the others again with `mishmish brain preset off`.")


def _why(ws: Workspace, spec: BrainSpec, place: int, preset: str | None, better: tuple[BrainSpec, str] | None) -> str:
    if brains.chain_setting(ws):
        return "in your list, in this place"
    if brains.settings(ws).get("prefer") in (spec.name, spec.project_entry) and place == 1:
        return "you put it first"
    if placed_by_you(ws):
        return "in the order you gave"
    if better and better[0].session_key == spec.session_key:
        return better[1]
    if spec.role == "legume":
        return "the last resort: it can't work on the project"
    if place == 1 and (preset in (None, AUTO, PRIVATE) or brains.effective_mode(ws) != "auto"):
        return "your first brain"
    if preset == ECONOMY:
        if spec.is_local:
            return "costs nothing"
        if spec.kind in brains.PROGRAMS:
            return "a subscription you already pay for"
        cost = price(ws, spec.kind)
        return f"its price isn't known, so it comes after the others: mishmish brain price {spec.kind} IN OUT" if cost is None else f"${cost:g} for a million tokens in and out"
    if preset == BEST:
        return "on this computer, so after the others" if spec.is_local else "its strong model, in the usual order"
    return "on this computer" if spec.is_local else "in the usual order"


def explain(ws: Workspace) -> list[dict]:
    """Every brain set up here: its place and why, or why it isn't used. It asks nothing of any brain."""
    from . import homestore

    preset, rows = chosen(ws), []
    chain = brains.resolve_chain(ws)
    better = moved_by_results(ws)
    for place, spec in enumerate(chain, 1):
        state = brains.health(ws, spec)
        rows.append({"entry": spec.project_entry, "label": brains.key_label(spec.project_entry), "place": place, "why": _why(ws, spec, place, preset, better),
                     "model": spec.model, "ok": state.ok, "state": brains.describe_health(spec, state)})
    there = {s.project_entry for s in chain}
    usual = {s.project_entry for s in brains.usual_chain(ws)}
    for spec in brains.project_inventory(ws):
        entry = spec.project_entry
        if entry in there:
            continue
        if entry in usual:
            why = refusal(ws, spec) or "left out"
        elif brains.project_disabled(ws, spec):
            why = "you blocked it in this project"
        elif brains.chain_setting(ws):
            why = "not in your list"
        elif spec.kind in brains.PROGRAMS and spec.account != brains.account_for(ws, spec.kind):
            why = "another account: only you change accounts"
        elif spec.kind in brains.PROGRAMS and homestore.consent(spec.kind) is not True:
            why = "you haven't said that it may be used"
        elif spec.role == "legume":
            why = "turned off"
        else:
            why = "not set up as a backup"
        rows.append({"entry": entry, "label": brains.key_label(entry), "place": None, "why": why, "model": spec.model, "ok": False, "state": ""})
    return rows
