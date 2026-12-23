"""The router decides which brain answers a turn, following the owner's switch mode (spec §5.1 to §5.7).

    auto   warns, switches at the threshold or on failure, and says so
    ask    warns and proposes. Without an answer it never leaves for another vendor
    off    warns only. When the brain is out, only the floor replies

It never moves to another account of the same kind unless the owner's own list names it, and a switch is never silent.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Callable

from . import accounts, brains, handoff, homestore, legume, policy, presets, usage
from .brains import BrainSpec, Health
from .failures import BrainFailure
from .safety import ALLOW, ALWAYS, ApprovalRequest
from .tools import ToolBox
from .workspace import Workspace

DEFAULT_COOLDOWN = {"limit": 1800, "auth": 900, "billing": 21600, "model_missing": 3600,
                    "overloaded": 120, "network": 60, "unknown": 120}
RETRY_DELAYS = {"overloaded": (1, 3, 8), "network": (1, 3, 8), "unknown": (1,)}
LOGIN_SWEEP_SECONDS = 6 * 3600
WARN_PERCENT, SWITCH_PERCENT, LAST_WORDS_PERCENT = 80.0, 95.0, 90.0


@dataclass
class Brain:
    spec: BrainSpec
    provider: Any
    toolbox: ToolBox
    prompt: Callable[[str], str]

    @property
    def is_legume(self) -> bool:
        return self.spec.role == "legume"


@dataclass
class Turn:
    """What the router remembers within one turn."""

    session: str
    channel: str
    approver: Any
    emit: Callable[[str], None]
    tried: set = field(default_factory=set)
    attempts: dict = field(default_factory=dict)
    local_only: bool = False
    failure: BrainFailure | None = None
    declined_cross_vendor: bool = False
    required: str | None = None
    partial: bool = False
    out_account: BrainSpec | None = None  # an account that ran out this turn
    saved: list = field(default_factory=list)  # queued requests you said yes to, until a real brain has answered


def one_shot_request(summary: str, detail: str, reason: str) -> ApprovalRequest:
    """A yes or no for this one decision. There's no "always", because nothing here should become permanent by a tap."""
    return ApprovalRequest("brain", {}, summary, summary, detail, reason, "", {}, uuid.uuid4().hex[:10], offer_always=False)


class Router:
    def __init__(self, ws: Workspace, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time,
                 factory: Callable[[Workspace, BrainSpec], Any] | None = None):
        self.ws = ws
        self.sleep, self.clock = sleep, clock
        self.factory = factory or brains.build_provider
        self._providers: dict[tuple, Any] = {}
        self._guard = threading.Lock()

    # ---------------------------------------------------------------- building a brain
    def _provider(self, spec: BrainSpec):
        """Providers are kept per brain, account and model. Raises if this brain can't be built."""
        spec = self._resolved(spec)
        presets.check(self.ws, spec)  # also for one that was made before Private was turned on
        key = (spec.name, spec.account, spec.model, brains.ollama_url(self.ws) if spec.is_local else "")
        with self._guard:
            if key not in self._providers:
                self._providers[key] = self.factory(self.ws, spec)
            return self._providers[key]

    def _resolved(self, spec: BrainSpec) -> BrainSpec:
        if spec.role != "legume" or spec.model:
            return spec
        return replace(spec, model=legume.legume_model(self.ws, spec))

    def brain(self, spec: BrainSpec) -> Brain:
        provider = self._provider(spec)
        if spec.role == "legume":
            return Brain(spec, provider, legume.CaretakerToolBox(self.ws), lambda channel: legume.system_prompt(self.ws, channel))
        toolbox = ToolBox(self.ws, min_mode="careful" if spec.role == "worker" else None)
        return Brain(spec, provider, toolbox, self.ws.system_prompt)

    def main_provider(self):
        """The first brain's provider, or None when it can't be built right now."""
        try:
            return self._provider(brains.resolve_chain(self.ws)[0])
        except Exception:
            return None

    # ---------------------------------------------------------------- health and usage
    def _usable(self, spec: BrainSpec) -> bool:
        if not brains.health(self.ws, spec, self.clock()).ok:
            return False
        try:
            self._provider(spec)
            return True
        except presets.NotPrivate:
            return False  # nothing is wrong with it
        except Exception as e:  # "this brain is unavailable", never a failed startup
            homestore.set_cooldown(spec.key, self.clock() + DEFAULT_COOLDOWN["unknown"], "unknown", str(e))
            return False

    def read_usage(self, spec: BrainSpec) -> dict | None:
        """The newest usage this account has reported. Costs nothing."""
        return usage.newest(spec)

    def _highest(self, spec: BrainSpec) -> dict | None:
        return usage.highest(self.read_usage(spec), self.clock(), model=spec.model)

    def _is_low(self, spec: BrainSpec) -> bool:
        top = self._highest(spec)
        return bool(top and top["used_percent"] >= brains.percent(self.ws, "switch_percent", SWITCH_PERCENT))

    def warn_usage(self, spec: BrainSpec, turn: Turn) -> None:
        """Warn once per limit window, and early when the current pace would run out before the reset."""
        reading = self.read_usage(spec)
        now = self.clock()
        threshold = brains.percent(self.ws, "warn_percent", WARN_PERCENT)
        for window in usage.live_windows(reading, now, model=spec.model):
            label = usage.window_label(window)
            stamp = f"{spec.key}:{window['name']}:{window.get('resets_at')}"
            if window["used_percent"] >= threshold and homestore.once("warned", stamp):
                resets = f", resets at {usage.clock(window['resets_at'], now)}" if window.get("resets_at") else ""
                turn.emit(f"⚠ {spec.label} has {usage.percent_left(window['used_percent'])}% left in its {label} quota{resets}.")
            pace = usage.forecast(spec.key, window, now)
            if pace and homestore.once("forecast", stamp):
                turn.emit(f"⏳ At this pace, {spec.label} runs out in {usage.in_words(pace[0])} "
                          f"and resets in {usage.in_words(pace[1])}.")

    # ---------------------------------------------------------------- project state
    def _state(self) -> dict:
        return self.ws.read_brain_state()

    def _save_state(self, **changes: Any) -> None:
        self.ws.update_brain_state(changes)

    def _approved_entry(self) -> str | None:
        approved = self._state().get("approved_brain")
        if approved in brains.PROGRAMS:
            return f"{approved}@{brains.account_for(self.ws, approved)}"  # older project state stored only the program
        return approved

    # ---------------------------------------------------------------- choosing
    def choose(self, turn: Turn) -> Brain | None:
        """The brain for this turn, or None for the floor."""
        self.ws.reload()
        chain = [s for s in brains.resolve_chain(self.ws) if s.session_key not in turn.tried]
        if turn.required:
            chain = [s for s in chain if s.project_entry == turn.required]
        if turn.local_only:  # no network: skip straight to local brains
            chain = [s for s in chain if s.is_local]
        mode = brains.effective_mode(self.ws)
        if chain and policy.shared_now(self.ws, turn.channel):
            chain = self._confined(chain, turn, mode)
        if not chain:
            return None
        spec = {"auto": self._pick_auto, "ask": self._pick_ask, "off": self._pick_off}[mode](chain, turn)
        if spec is None:
            return None
        if not turn.required:  # an explicit selection already announced the correct account
            self._announce(spec, turn)
        self.warn_usage(spec, turn)
        return self.brain(self._choose_model(spec, turn, mode))

    def _confined(self, chain: list[BrainSpec], turn: Turn, mode: str) -> list[BrainSpec]:
        """Other people can read this conversation, so only brains that can be kept to the mishmish's checked tools answer."""
        kept = []
        for spec in chain:
            try:
                decision = policy.brain(self.ws, self._provider(spec), turn.channel, spec.label)
            except Exception:
                kept.append(spec)  # it can't be built: choosing finds out, and says why
                continue
            if decision.allowed:
                kept.append(spec)
                continue
            if turn.failure is None:
                turn.failure = BrainFailure("model_missing", decision.reason)
            if mode != "auto" and spec == chain[0]:
                return []  # your main brain is out of the question here, and changing brains by itself wasn't your choice
        return kept

    def _choose_model(self, spec: BrainSpec, turn: Turn, mode: str) -> BrainSpec:
        """Check-ins use the everyday model. When usage runs low on the strong model, step down before changing vendor."""
        everyday = spec.everyday_model
        if spec.model == everyday or spec.role in ("legume", "worker"):
            return spec
        if turn.channel == "heartbeat":
            return replace(spec, model=everyday)
        if brains.chain_setting(self.ws) and brains.level(self.ws):
            return spec  # the owner chose the level for their list: it changes only when they change it
        top = self._highest(spec)
        if not top or top["used_percent"] < brains.percent(self.ws, "warn_percent", WARN_PERCENT):
            return spec
        stamp = f"{spec.key}:{top['name']}:{top.get('resets_at')}"
        state = self._state()
        if state.get("cheaper_window") == stamp:
            return replace(spec, model=everyday)
        if mode == "off" or state.get("cheaper_declined") == stamp:
            return spec
        if mode == "auto":
            self._save_state(cheaper_window=stamp)
            turn.emit(f"🌿 {spec.label} has {usage.percent_left(top['used_percent'])}% left in its {usage.window_label(top)} quota, "
                      f"so I'm using its everyday model ({everyday or 'default'}).")
            return replace(spec, model=everyday)
        self._save_state(cheaper_declined=stamp)  # one question per window
        question = (f"{spec.label} has {usage.percent_left(top['used_percent'])}% left in its {usage.window_label(top)} quota. "
                    f"Use its everyday model ({everyday or 'default'}) to make it last?")
        if turn.approver is not None and self._yes(question, "using a cheaper model", turn):
            self._save_state(cheaper_window=stamp)
            return replace(spec, model=everyday)
        return spec

    def _yes(self, question: str, summary: str, turn: Turn) -> bool:
        try:
            return turn.approver(one_shot_request(summary, question, "this changes which model answers")) in (ALLOW, ALWAYS)
        except Exception:
            return False

    def expected(self) -> BrainSpec | None:
        """The brain the next message should go to, for showing you. Keep it in step with the _pick_ methods below.

        It asks nothing and spends nothing. When your yes is needed, or nothing can answer, it names your main brain,
        and the health of that brain says why it won't answer. A brain that fails on the next message still moves on.
        """
        chain = brains.resolve_chain(self.ws)
        if not chain:
            return None
        main = chain[0]
        mode = brains.effective_mode(self.ws)
        if mode == "off":
            return main

        def ok(spec: BrainSpec) -> bool:
            return brains.health(self.ws, spec, self.clock()).ok

        if mode == "auto":
            return self._auto_candidate([s for s in chain if ok(s)]) or main
        if ok(main) and not self._is_low(main):
            return main
        approved = self._approved_entry()
        for spec in chain:
            if spec.project_entry == approved and spec.is_real and ok(spec):
                return spec
        if ok(main) or any(s.is_real and not s.is_local and s != main and ok(s) for s in chain):
            return main  # it will ask you first
        return next((s for s in chain if s.is_local and ok(s)), main)

    def fallback(self, active: BrainSpec | None) -> tuple[str, BrainSpec | None]:
        """Preview a fresh fallback from cached health, without probing or asking for approval."""
        mode = brains.effective_mode(self.ws)
        if mode == "off":
            return "off", None
        chain = brains.resolve_chain(self.ws)
        if not chain or active is None:
            return "none", None
        now = self.clock()
        usable = [s for s in chain if s.session_key != active.session_key and brains.health(self.ws, s, now).ok]
        if mode == "auto":
            target = self._auto_candidate(usable)
            return ("next", target) if target else ("none", None)
        approved = self._approved_entry()
        for spec in usable:
            if spec.project_entry == approved and spec.is_real:
                return "next", spec
        options = self._cloud_candidates(usable, chain[0])
        if options:
            return "ask", options[0]
        target = next((s for s in usable if s.is_local), None)
        return ("next", target) if target else ("none", None)

    def _free_checkin(self, chain: list[BrainSpec], turn: Turn) -> BrainSpec | None:
        if turn.channel == "heartbeat" and brains.settings(self.ws).get("free_checkins"):
            for spec in chain:
                if spec.role == "legume" and self._usable(spec):
                    return spec
        return None

    def _pick_auto(self, chain: list[BrainSpec], turn: Turn) -> BrainSpec | None:
        checkin = self._free_checkin(chain, turn)
        if checkin:
            return checkin
        return self._auto_candidate([s for s in chain if self._usable(s)])

    def _auto_candidate(self, usable: list[BrainSpec]) -> BrainSpec | None:
        real = [s for s in usable if s.is_real]
        for i, spec in enumerate(real):
            # Leaving at the threshold only makes sense if another real brain is next. Otherwise someone with one brain
            # could lose shell and edits for days with 5% of their plan unused.
            if self._is_low(spec) and any(not self._is_low(other) for other in real[i + 1:]):
                continue
            return spec
        return usable[0] if usable else None

    @staticmethod
    def _cloud_candidates(chain: list[BrainSpec], main: BrainSpec) -> list[BrainSpec]:
        return [s for s in chain if s.is_real and not s.is_local and s != main]

    def _pick_off(self, chain: list[BrainSpec], turn: Turn) -> BrainSpec | None:
        main = brains.resolve_chain(self.ws)[0]
        return main if main in chain and self._usable(main) else None

    def _pick_ask(self, chain: list[BrainSpec], turn: Turn) -> BrainSpec | None:
        checkin = self._free_checkin(chain, turn)
        if checkin:
            return checkin
        full = brains.resolve_chain(self.ws)
        main = full[0]
        approved = self._approved_entry()
        if main in chain and self._usable(main):
            if self._is_low(main):
                for spec in chain:  # an earlier yes holds until this window resets
                    if spec.project_entry == approved and spec.is_real and self._usable(spec):
                        return spec
                return self._propose_early(main, chain, turn)
            if approved:
                self._save_state(approved_brain=None)  # §5.4: going back needs no new question
            return main
        if approved:
            for spec in chain:
                if spec.project_entry == approved and spec.is_real and self._usable(spec):
                    return spec
        options = [s for s in self._cloud_candidates(chain, main) if self._usable(s)]
        if options and not turn.declined_cross_vendor:
            target = options[0]
            if self._ask_switch(target, f"{self._out_text(main)} Switch to {brains.key_label(target.project_entry)}?", turn):
                self._save_state(approved_brain=target.project_entry)
                return target
            turn.declined_cross_vendor = True
        for spec in chain:  # no answer: only local help, and nothing goes to another vendor
            if spec.is_local and self._usable(spec):
                return spec
        return None

    def _propose_early(self, main: BrainSpec, chain: list[BrainSpec], turn: Turn) -> BrainSpec:
        """95% in ask mode: one question per limit window, and the current brain stays until it's answered."""
        options = [s for s in chain if s.is_real and s != main and self._usable(s) and not self._is_low(s)]
        if not options:
            return main
        target, top = options[0], self._highest(main) or {}
        stamp = f"{main.key}:{top.get('name')}:{top.get('resets_at')}"
        if self._state().get("asked_window") == stamp:
            return main
        self._save_state(asked_window=stamp)
        question = (f"{main.label} has {usage.percent_left(top.get('used_percent', 0))}% left in its {usage.window_label(top)} quota. "
                    f"Switch to {brains.key_label(target.project_entry)} now?")
        if self._ask_switch(target, question, turn):
            self._save_state(approved_brain=target.project_entry)
            return target
        return main

    def _ask_switch(self, target: BrainSpec, question: str, turn: Turn) -> bool:
        if turn.approver is None:
            turn.emit(f"{question} Nobody can answer here. Say yes with `mishmish brain use {target.project_entry}`, or set "
                      "`mishmish brain mode auto`.")
            return False
        request = one_shot_request(f"switching to {brains.key_label(target.project_entry)}", question,
                                   "this sends the conversation to another brain")
        try:
            return turn.approver(request) in (ALLOW, ALWAYS)
        except Exception:
            return False

    def _out_text(self, spec: BrainSpec) -> str:
        state = brains.health(self.ws, spec, self.clock())
        return f"{spec.label}: {brains.describe_health(spec, state, self.clock())}."

    def _announce(self, spec: BrainSpec, turn: Turn) -> None:
        """One short message per switch."""
        if spec.role == "legume":
            turn.emit(f"🌱 Using legume mode: a small model on this computer answers for now. It can't run commands or change files, and "
                      f"saves that for later. {self._why_legume()}")
            return
        last = handoff.last_brain(self.ws, turn.session)
        chain = {s.session_key: s for s in brains.resolve_chain(self.ws)}
        if turn.failure is not None:
            turn.emit(f"🌿 Using {self._named(spec, chain)} instead.")
            return
        if not last or last == spec.session_key:
            return
        before, order = chain.get(last), list(chain.values())
        if last in ("floor", "legume") or (before and spec in order and order.index(spec) < order.index(before)):
            name = {"floor": "", "legume": " Leaving legume mode."}.get(
                last, f" Moving back from {self._named(before, chain) if before else last}.")
            turn.emit(f"🌿 {self._named(spec, chain)} is available again.{name}")
        elif before is not None and not brains.health(self.ws, before, self.clock()).ok:
            state = brains.health(self.ws, before, self.clock())
            turn.emit(f"🌿 {before.label}: {brains.describe_health(before, state, self.clock())}. Using {spec.label}.")
        else:
            same_kind = last.partition("@")[0] == spec.name  # only the account changed, so name both, the normal login too
            turn.emit(f"🌿 Moving from {brains.key_label(last, same_kind)} to {brains.key_label(spec.session_key, same_kind)}.")

    @staticmethod
    def _named(spec: BrainSpec, chain: dict) -> str:
        """"Claude Code (bberry)" when the chain holds another account of the same kind, else just "Claude Code"."""
        if any(other.kind == spec.kind and other.session_key != spec.session_key for other in chain.values()):
            return brains.key_label(spec.session_key, show_default=True)
        return spec.label

    def _why_legume(self) -> str:
        if presets.private(self.ws):
            return "Private is on, so no brain outside this computer is asked."
        reasons = []
        for spec in brains.resolve_chain(self.ws):
            if spec.is_real:
                reasons.append(self._out_text(spec))
        return " ".join(reasons) or "no real brain is set up."

    # ---------------------------------------------------------------- when a brain fails
    def on_failure(self, brain: Brain, failure: BrainFailure, turn: Turn) -> str:
        """Returns "retry" (same brain) or "next". Short retries first, except after work may have started."""
        spec = brain.spec
        turn.failure = failure
        if failure.partial:
            turn.partial = True
        attempt = turn.attempts.get(spec.session_key, 0)
        delays = RETRY_DELAYS.get(failure.kind, ())
        if attempt < len(delays) and not turn.partial:
            turn.attempts[spec.session_key] = attempt + 1
            self.sleep(delays[attempt])
            return "retry"
        self._cool_down(spec, failure)
        turn.tried.add(spec.session_key)
        if failure.kind == "limit":
            turn.out_account = spec
        if failure.kind == "network":
            turn.local_only = True
        turn.emit(self._failure_text(spec, failure))
        return "next"

    def _cool_down(self, spec: BrainSpec, failure: BrainFailure) -> None:
        now = self.clock()
        if failure.kind == "limit" and spec.kind == "claude_code" and usage.claude_block(
            homestore.usage(spec.key), now, model=spec.model
        ):
            return  # health can now use the reported window directly, including model scope
        until = failure.retry_at
        if failure.kind == "limit" and not until:
            # Prefer the reset time the brain itself reported for the window that's full.
            windows = [w for w in usage.live_windows(self.read_usage(spec), now) if w.get("resets_at")]
            full = [w for w in windows if w["used_percent"] >= 99]
            if full:
                until = max(w["resets_at"] for w in full)
        homestore.set_cooldown(spec.key, until or now + DEFAULT_COOLDOWN.get(failure.kind, 120), failure.kind, str(failure))

    def _failure_text(self, spec: BrainSpec, failure: BrainFailure) -> str:
        if failure.kind == "limit":
            state = brains.health(self.ws, spec, self.clock())
            return f"🥀 {spec.label} hit its limit ({brains.describe_health(spec, state, self.clock())})."
        if failure.kind == "auth":
            return f"🔑 {spec.label} needs you to sign in again: `{accounts.login_command(spec.name, spec.account)}`."
        if failure.kind == "billing":
            return f"💳 {spec.label} has a billing problem: {str(failure)[:200]}"
        if failure.kind == "model_missing":
            return f"🥀 {spec.label} can't find its model: {str(failure)[:200]}. Change it with `mishmish brain model {spec.name}`."
        if failure.kind in ("overloaded", "network"):
            return f"🥀 {spec.label} isn't reachable right now ({failure.kind})."
        return f"🥀 {spec.label} failed: {str(failure)[:300]}"

    # ---------------------------------------------------------------- accounts
    def offer_accounts(self, spec: BrainSpec, turn: Turn) -> None:
        """An account ran out, and mishmish has moved on. It never hops to another account by itself: the owner taps."""
        from .brain_cli import accounts_to_offer

        others, left_out = accounts_to_offer(self.ws, spec)
        why_not = "; ".join(left_out)
        if not others:
            if left_out:
                turn.emit(f"{spec.label} account {spec.account} is out, and no other account can take over: {why_not}.")
            return
        lines = [accounts.summary(spec.kind, a, self.clock()) for a in others]
        text = f"{spec.label} account {spec.account} is out. Your other accounts: " + "; ".join(lines) + "."
        if left_out:
            text += f" Not offered: {why_not}."
        if turn.approver is None:
            turn.emit(f"{text} Change with: mishmish brain use {spec.kind} --account NAME")
            return
        request = one_shot_request(f"changing {spec.label} account", text, "only you change accounts")
        request.choices = [(a, accounts.summary(spec.kind, a, self.clock())) for a in others]
        try:
            answer = turn.approver(request)
        except Exception:
            return
        if answer in others:  # stays until the owner changes it: going back by itself would be cycling around limits
            current = dict(brains.settings(self.ws).get("accounts") or {})
            current[spec.kind] = answer
            self.ws.save_config({"brains": {"accounts": current}})
            turn.emit(f"🌿 {spec.label} will use account {answer} from now on.")

    # ---------------------------------------------------------------- last words
    def wants_last_words(self, spec: BrainSpec, session: str) -> str | None:
        """A window stamp when the brain should leave a note: once per window, while it can still think."""
        if not spec.is_real or spec.is_local:
            return None
        top = self._highest(spec)
        if not top or top["used_percent"] < brains.percent(self.ws, "last_words_percent", LAST_WORDS_PERCENT):
            return None
        stamp = f"{spec.key}:{top['name']}:{top.get('resets_at')}"
        return stamp if homestore.once("last_words", f"{session}:{stamp}") else None

    # ---------------------------------------------------------------- free login checks
    def sweep_logins(self, notify: Callable[[str], None] | None = None, force: bool = False) -> None:
        """Run the vendors' free status commands now and then, so an expired login shows up before it's needed."""
        now = self.clock()
        if not force and now - homestore.login_sweep() < LOGIN_SWEEP_SECONDS:
            return
        homestore.set_login_sweep(now)
        from .brain_cli import login_ok

        for spec in brains.resolve_chain(self.ws):
            ok = login_ok(self.ws, spec)
            if ok is None:
                continue
            before = homestore.login_state(spec.key)
            homestore.set_login_state(spec.key, ok)
            if before is True and not ok and notify:
                notify(f"🔑 {spec.label} is no longer signed in. Before you need it: `{accounts.login_command(spec.name, spec.account)}`.")


__all__ = ["Brain", "Health", "Router", "Turn", "one_shot_request"]
