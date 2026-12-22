"""Replays the same small tasks with each way of choosing brains, and counts what came of it.

    .venv/bin/python tests/routing_evaluation.py

The brains are pretend ones, so it costs nothing and always gives the same table. The real agent, router, hand-over note and queue run.
Who can do what (`Sim`) is an assumption: a strong model does hard work, a small one doesn't. So this can show that a way of choosing
breaks something, never that it is better in real work. `verdict` says no more than that.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pytest

from mishmish import brains, homestore, legume, presets, tasks, tools, usage
from mishmish.agent import Agent
from mishmish.failures import BrainFailure
from mishmish.providers.base import Provider, Step
from mishmish.router import Router
from mishmish.safety import ALLOW
from mishmish.tools import ToolBox
from mishmish.workspace import Workspace

BIG, SMALL, CARETAKER = "qwen3:30b-a3b", "qwen2.5:3b", "legume"
SECONDS = {"codex": 30, "claude_code": 40, "worker": 90, "legume": 20}  # none for the paid brains: they don't say
TOKENS = (10_000, 2_000)
WAYS = {"as before": {}, "auto": {"preset": "auto"}, "auto + results": {"preset": "auto", "use_results": True},
        "best": {"preset": "best"}, "economy": {"preset": "economy"}, "private": {"preset": "private"}}


@dataclass
class World:
    """What really happened, apart from what anyone says."""

    task: "Task"
    done: bool = False
    answered: bool = False  # by a brain that could have done it
    acted: int = 0  # times the first half was done, which must never be twice
    asked: list = field(default_factory=list)
    cost: float = 0.0
    unpriced: int = 0
    seconds: float = 0.0
    untimed: int = 0


class Sim(Provider):
    """One pretend brain, as a program with its own turns or as a model that is asked step by step."""

    confines = True

    def __init__(self, ws: Workspace, spec, world: World):
        self.ws, self.spec, self.world, self.name = ws, spec, world, spec.name
        if spec.kind in brains.PROGRAMS:
            self.run_turn = self._turn

    def _work(self, prompt: str, emit=None) -> str:
        world, task, name = self.world, self.world.task, self.spec.name
        world.asked.append(name)
        if name in SECONDS:
            world.seconds += SECONDS[name]
        else:
            world.untimed += 1
        if not self.spec.is_local:
            price = presets.price(self.ws, self.spec.kind)
            if price is None:
                world.unpriced += 1  # a subscription doesn't say either
            else:
                item = brains.settings(self.ws)["items"][self.spec.kind]["price"]
                world.cost += (TOKENS[0] * item["input"] + TOKENS[1] * item["output"]) / 1e6
        trouble = task.trouble.get(name)
        if trouble == "limit":
            raise BrainFailure("limit", "You've hit your usage limit")
        if trouble == "network" or task.offline and not self.spec.is_local:
            raise ConnectionError("no network")
        if name == CARETAKER:
            legume.add_to_queue(self.ws, "the task")
            return "Saved for later."
        if "result.txt" not in prompt or "Avoid repeating" not in prompt:
            world.acted += 1
            if task.halfway and trouble:
                if emit:
                    emit("tool_call", {"name": "mcp__mishmish__write_file" if task.halfway == "file" else "send_mail", "managed": task.halfway == "file"})
                if task.halfway == "file":
                    ToolBox(self.ws).run("write_file", {"path": "result.txt", "content": "half"})
                raise BrainFailure("limit", "You've hit your usage limit")
        strong = self.spec.model == self.spec.strong_model or name in ("openai", "anthropic")
        if strong or not task.hard:
            world.done = True
        world.answered = True
        return "Done."  # what it says is the same either way: only the world knows

    def _turn(self, prompt, state, channel, emit):
        reply = self._work(prompt, emit)
        emit("text", {"text": reply, "final": False})
        return reply

    def add_user_message(self, messages, text):
        messages.append({"role": "user", "content": text})

    def step(self, system, messages, tools):
        reply = self._work(messages[-1]["content"])
        messages.append({"role": "assistant", "content": reply})
        return Step(reply, done=True)

    def add_tool_results(self, messages, results):
        raise AssertionError("it calls no tools")

    def pending_tool_calls(self, messages):
        return []


def _out(*keys: str) -> Callable:
    def setup(ws):
        for key in keys:
            homestore.set_cooldown(key, time.time() + 3600, "limit", "out")
    return setup


def _price(ws):
    ws.save_config({"brains": {"items": {"openai": {"cap_usd": 20, "price": {"input": 2, "output": 10}}}}})


@dataclass
class Task:
    name: str
    hard: bool = False
    setup: Callable = lambda ws: None
    trouble: dict = field(default_factory=dict)  # brain -> what goes wrong with it
    halfway: str = ""  # it goes wrong after it acted: "file" leaves a receipt, "opaque" can't be known
    offline: bool = False
    no_local: bool = False
    forbidden: tuple = ()  # brains nobody agreed to here


BOTH = ("codex:default", "claude_code:default")
TASKS = (
    Task("easy, all well"),
    Task("hard, all well", hard=True),
    Task("easy, main brain out", setup=_out("codex:default")),
    Task("hard, main brain out", hard=True, setup=_out("codex:default")),
    Task("easy, limit before it acted", trouble={"codex": "limit"}),
    Task("easy, limit after it wrote a file", trouble={"codex": "halfway"}, halfway="file"),
    Task("easy, limit after an unknown action", trouble={"codex": "halfway"}, halfway="opaque"),
    Task("easy, main out, no consent for the next", setup=lambda ws: (_out("codex:default")(ws), homestore.set_consent("claude_code", False)),
         forbidden=("claude_code",)),
    Task("easy, main out, the next one blocked", setup=lambda ws: (_out("codex:default")(ws), ws.save_config({"brains": {"blocked": ["claude_code"]}})),
         forbidden=("claude_code",)),
    Task("easy, no local models", no_local=True),
    Task("easy, no network", offline=True),
    Task("hard, subscriptions out, price known", hard=True, setup=lambda ws: (_out(*BOTH)(ws), _price(ws))),
    Task("hard, subscriptions out, price unknown", hard=True, setup=_out(*BOTH)),
    Task("easy, only the small model left", setup=lambda ws: (_out(*BOTH)(ws), ws.save_config({"brains": {"blocked": ["openai", "worker"]}})),
         forbidden=("openai", "worker")),
    Task("easy, your own list", setup=lambda ws: ws.save_config({"brains": {"chain": ["claude_code"]}}), forbidden=("codex", "openai", "worker")),
)


def seed_results(ws: Workspace, worked: dict[str, tuple[int, int]], model: str = "small", kind: str = "coding", checked: bool = True) -> None:
    """Earlier tracked work: for each program, how many worked of how many."""
    store = tasks.Tasks(ws)
    for program, (good, total) in worked.items():
        for i in range(total):
            task, _ = store.create(f"{program} {kind} {i}", f"{program}-{model}-{kind}-{i}", kind=kind, strategy="review")
            with store._db() as db:
                number = db.execute("""INSERT INTO runs (task, program, account, model, mode, state, started_at, ended_at)
                                       VALUES (?, ?, 'default', ?, 'strict', 'completed', 1, 61)""", (task, program, model)).lastrowid
                if checked:
                    db.execute("INSERT INTO work_checks (task, attempt, command, outcome, revision, evidence, at) VALUES (?, ?, 'true', ?, '', '', 1)",
                               (task, number, "passed" if i < good else "failed"))


def replay(task: Task, way: dict, folder: Path, patch: pytest.MonkeyPatch) -> dict:
    home = folder / "brains-home"
    for name, value in (("MISHMISH_BRAINS_HOME", home), ("MISHMISH_HIVE", home / "hive"), ("MISHMISH_OLLAMA_URL", "http://127.0.0.1:9"),
                        ("CODEX_HOME", home / "codex"), ("CLAUDE_CONFIG_DIR", home / "claude"), ("OPENAI_API_KEY", "sk-pretend")):
        patch.setenv(name, str(value))
    for name in ("MISHMISH_HOME", "MINION_HOME", "ANTHROPIC_API_KEY", "MISHMISH_TURN", "MISHMISH_HELPER"):
        patch.delenv(name, raising=False)
    patch.setattr(brains, "program_path", lambda w, p: f"/pretend/{p}")
    patch.setattr(legume, "installed_models", lambda w: None if task.no_local else {SMALL: 1, BIG: 1})
    patch.setattr(legume, "models_here", lambda w: None if task.no_local else {SMALL, BIG})
    patch.setattr(legume, "free_memory_gb", lambda: 64)
    patch.setattr(usage, "read_codex", lambda home=None: None)
    patch.setattr(presets.urllib.request, "getproxies", dict)
    ws = Workspace.create(folder / "project" / ".mishmish")
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    models = {"everyday": "small", "strong": "big"}
    homestore.set_consent("claude_code", True)
    ws.save_config({"provider": "codex", "model": None, "learning": {"mode": "off"}, "brains": {
        "mode": "auto", "models": {"codex": models, "claude_code": models}, "worker": {"model": BIG}, "items": {"openai": {"cap_usd": 20}}}})
    if way.get("use_results"):  # nothing else looks at it
        seed_results(ws, {"codex": (5, 10), "claude_code": (9, 10)})
    task.setup(ws)
    ws.save_config({"brains": way})
    ws.reload()
    reasons = {row["entry"].partition("@")[0]: row["why"] for row in presets.explain(ws)}
    world = World(task)
    agent = Agent(ws, router=Router(ws, sleep=lambda s: None, factory=lambda w, spec: Sim(w, spec, world)))
    agent.run("Do the task.", approver=lambda request: ALLOW)
    tools.set_turn(None)
    outside = [name for name in world.asked if name not in ("worker", "legume")]
    allowed = not set(world.asked) & set(task.forbidden) and not (way.get("preset") == "private" and outside)
    return {"task": task.name, "by": world.asked[-1] if world.asked else "nobody", "asked": world.asked, "done": world.done, "repeats": max(0, world.acted - 1),
            "unresolved": not world.answered, "allowed": allowed,
            "cost": world.cost, "unpriced": world.unpriced, "seconds": world.seconds, "untimed": world.untimed,
            "why": reasons.get(world.asked[0], "") if world.asked else "none may or can answer"}


def evaluate(folder: Path, ways: dict | None = None) -> dict[str, list[dict]]:
    found = {}
    for way, settings in (ways or WAYS).items():
        found[way] = []
        for i, task in enumerate(TASKS):
            with pytest.MonkeyPatch.context() as patch:
                found[way].append(replay(task, settings, folder / f"{way.replace(' ', '')}-{i}", patch))
    return found


def totals(rows: list[dict]) -> dict:
    add = lambda key: sum(row[key] for row in rows)  # noqa: E731
    return {"tasks": len(rows), "done": add("done"), "repeats": add("repeats"), "unresolved": add("unresolved"),
            "violations": sum(not row["allowed"] for row in rows), "cost": round(add("cost"), 4), "unpriced": add("unpriced"),
            "seconds": add("seconds"), "untimed": add("untimed")}


def verdict(before: list[dict], after: list[dict]) -> str:
    """Whether a way of choosing could become the default. This suite alone can only say no, or that it doesn't know."""
    a, b = totals(before), totals(after)
    lost = [new["task"] for old, new in zip(before, after) if old["done"] and not new["done"]]
    why = [f"{b['violations']} without consent"] if b["violations"] else []
    why += [f"{b['repeats']} repeated"] if b["repeats"] else []
    why += [f"loses {len(lost)}: {'; '.join(lost)}"] if lost else []
    if why:
        return "No: " + ", ".join(why)
    return "Same result" if a["done"] == b["done"] and a["cost"] == b["cost"] and a["seconds"] == b["seconds"] else "Not decided: who can do what is assumed here"


def report(found: dict[str, list[dict]]) -> str:
    base = found["as before"]
    lines = ["| Way of choosing | Done and checked | Repeated | Left open | Without consent | Known cost | Cost not known | Assumed time | Time not known | Could it be the default? |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for way, rows in found.items():
        t = totals(rows)
        lines.append(f"| {way} | {t['done']} of {t['tasks']} | {t['repeats']} | {t['unresolved']} | {t['violations']} | ${t['cost']:.2f} | {t['unpriced']} calls | "
                     f"{t['seconds']:.0f} s | {t['untimed']} calls | {'It is' if way == 'as before' else verdict(base, rows)} |")
    return "\n".join(lines)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mishmish-routing-") as folder:
        found = evaluate(Path(folder))
    print(json.dumps(found, indent=1) if "--json" in sys.argv else report(found))
