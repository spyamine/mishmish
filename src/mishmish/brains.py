"""Brains: the chain of ways a mishmish can think, and whether each one can think right now.

A brain combines a kind, an account or key, and models. The chain is the ordered list of brains to try. Without the owner's
own list, each kind appears once, using its current account, which is what makes "never hop between accounts" structural
(spec §5.1). With a list (`brains.chain`, 2026-12-09 spec), it holds exactly the brains and accounts the owner named.

All of this is read from this computer's settings only (`brains` in config.local.json): a project's committed
config.json can't choose what gets executed, which account is used or where data goes.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field, replace

from . import homestore
from .compat import getenv
from .workspace import Workspace

KINDS = ("codex", "claude_code", "anthropic", "openai", "ollama")
PROGRAMS = ("codex", "claude_code")  # programs that can be detected on this computer and asked about as backups
API_KINDS = ("anthropic", "openai")
LABELS = {"codex": "Codex", "claude_code": "Claude Code", "anthropic": "Claude API", "openai": "OpenAI API",
          "worker": "Local worker", "legume": "Legume mode"}
MODES = ("auto", "ask", "off")
DEFAULT_MODE = "ask"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
# Spending caps stop at an estimate. With no price set, assume an expensive model: a cap that stops early beats a surprise.
DEFAULT_PRICE = {"input": 15.0, "output": 75.0}  # dollars per million tokens


@dataclass(frozen=True)
class BrainSpec:
    name: str  # "codex", "claude_code", "anthropic", "openai", "worker" or "legume"
    kind: str
    role: str = "main"  # "main" | "backup" | "api" | "worker" | "legume"
    account: str = "default"
    model: str | None = None  # what chat uses right now
    strong_model: str | None = None  # delegated coding uses this
    cap_usd: float | None = None
    everyday_model: str | None = None  # check-ins use this, and the cheaper-model step falls back to it

    @property
    def label(self) -> str:
        return LABELS.get(self.name, self.name)

    @property
    def key(self) -> str:
        """Where its limits are tracked: per account, because limits belong to the account."""
        return f"{self.kind}:{self.account}"

    @property
    def context_key(self) -> str:
        if self.is_local:
            return f"{self.key}:{self.role}:{self.model or 'default'}"
        return self.key

    @property
    def session_key(self) -> str:
        """Which history it continues. A thread can't resume under another account, so accounts keep separate ones."""
        return self.name if self.account == "default" else f"{self.name}@{self.account}"

    @property
    def project_entry(self) -> str:
        return f"{self.name}@{self.account}" if self.kind in PROGRAMS else self.name

    @property
    def is_local(self) -> bool:
        return self.kind == "ollama"

    @property
    def is_real(self) -> bool:
        """A real worker, unlike the caretaker at the bottom of the chain."""
        return self.role != "legume"


@dataclass
class Health:
    status: str  # "ready" | "cooling" | "login" | "billing" | "over_cap" | "missing" | "off"
    detail: str = ""
    until: float | None = None
    extra: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ready"


def key_label(key: str, show_default: bool = False) -> str:
    """"Claude Code (personal)" for the session key claude_code@personal. show_default names the normal login too."""
    name, _, account = (key or "").partition("@")
    account = account or ("default" if show_default else "")
    label = LABELS.get(name, name)
    return f"{label} ({account})" if account else label


def settings(ws: Workspace) -> dict:
    cfg = ws.config.get("brains")
    return cfg if isinstance(cfg, dict) else {}


def mode(ws: Workspace) -> str:
    value = settings(ws).get("mode")
    return value if value in MODES else DEFAULT_MODE


def level(ws: Workspace) -> str | None:
    """"everyday" or "strong" for every brain (`mishmish brain level`), or None: each brain's own chat setting."""
    from .levels import LEVELS

    value = settings(ws).get("level")
    return value if value in LEVELS else None


def effective_mode(ws: Workspace) -> str:
    """With the owner's own list, switching is always automatic: choosing the list is the consent, and a check-in or a
    server being watched has nobody to answer a question."""
    return "auto" if chain_setting(ws) else mode(ws)


def percent(ws: Workspace, name: str, default: float) -> float:
    try:
        return float(settings(ws).get(name, default))
    except (TypeError, ValueError):
        return default


def claude_command(ws: Workspace) -> str:
    return getenv("CLAUDE_COMMAND") or settings(ws).get("claude_command") or "claude"


def ollama_url(ws: Workspace) -> str:
    return (getenv("OLLAMA_URL") or settings(ws).get("ollama_url") or DEFAULT_OLLAMA_URL).rstrip("/")


def program_path(ws: Workspace, program: str) -> str | None:
    if program == "codex":
        return shutil.which(ws.config["codex"].get("command") or "codex")
    if program == "claude_code":
        return shutil.which(claude_command(ws))
    return None


def pending_consent(ws: Workspace) -> list[str]:
    """Programs on this computer that could be backups but nobody has answered for yet."""
    main = main_kind(ws)
    return [p for p in PROGRAMS if p != main and program_path(ws, p) and homestore.consent(p) is None
            and not project_disabled(ws, _spec(ws, p, p, "backup"))
            and not any(parse_entry(e)[0] == p for e in enabled_entries(ws))]


def _list(ws: Workspace, key: str) -> list[str]:
    value = settings(ws).get(key)
    return [str(v) for v in value] if isinstance(value, list) else []


def _order(ws: Workspace) -> list[str]:
    return _list(ws, "order")


def chain_setting(ws: Workspace) -> list[str] | None:
    """The owner's own list (`mishmish brain chain`), or None when the automatic chain applies."""
    value = settings(ws).get("chain")
    entries = [str(v) for v in value if str(v).strip()] if isinstance(value, list) else []
    return entries or None


def parse_entry(entry: str) -> tuple[str, str | None]:
    """"claude_code@bberry" -> ("claude_code", "bberry"); "codex" -> ("codex", None), meaning its account in use."""
    name, _, account = entry.partition("@")
    return name, account or None


def enabled_entries(ws: Workspace) -> list[str]:
    value = settings(ws).get("enabled")
    return [str(e) for e in value] if isinstance(value, list) else []


def project_disabled(ws: Workspace, spec: BrainSpec) -> bool:
    value = settings(ws).get("blocked")
    blocked = value if isinstance(value, list) else []
    selection = spec.project_entry
    return selection in blocked or (spec.name in blocked and selection not in enabled_entries(ws))


def _cap(item) -> float | None:
    try:
        return float(item["cap_usd"]) if isinstance(item, dict) else None
    except (KeyError, TypeError, ValueError):
        return None


def main_kind(ws: Workspace) -> str:
    """The brain the user chose. Once a local chain exists, a committed `provider` no longer has a say (spec §12)."""
    for entry in chain_setting(ws) or []:
        name = parse_entry(entry)[0]
        if name in KINDS and name != "ollama":
            return name
    for name in _order(ws):
        if name in KINDS and name != "ollama":
            return name
    provider = ws.config.get("provider")
    return provider if provider in KINDS else "anthropic"


def _models(ws: Workspace, kind: str) -> dict:
    value = (settings(ws).get("models") or {}).get(kind)
    return value if isinstance(value, dict) else {}


def account_for(ws: Workspace, kind: str) -> str:
    from . import accounts

    return accounts.current(ws, kind)


def _spec(ws: Workspace, name: str, kind: str, role: str, cap: float | None = None, account: str | None = None) -> BrainSpec:
    models = _models(ws, kind)
    # The project's own `model` only ever applied to its own provider, and only while there's no local chain.
    legacy = ws.config.get("model") if kind == ws.config.get("provider") and not _order(ws) else None
    everyday, strong = models.get("everyday") or legacy, models.get("strong")
    account = account_for(ws, kind) if account is None else account
    from . import presets

    chosen = level(ws) or (None if models.get("chat") else presets.level(ws, kind))
    if chosen:  # the same level on every brain, so a switch doesn't change the work (2026-12-09 spec, section 5.3)
        from . import accounts, levels

        env = accounts.env_for(kind, account) if kind in accounts.ENV_VAR else None
        everyday = everyday or levels.default_model(kind, "everyday", env)
        strong = strong or levels.default_model(kind, "strong", env)
        chat = strong if chosen == "strong" else everyday
    else:
        chat = strong if models.get("chat") == "strong" and strong else everyday
    return BrainSpec(name, kind, role, account, chat, strong, cap, everyday)


def resolve_chain(ws: Workspace) -> list[BrainSpec]:
    """The brains to try, best first, as the preset has it (presets.py). Without one, the usual chain."""
    from . import presets

    return presets.arrange(ws, usual_chain(ws))


def usual_chain(ws: Workspace) -> list[BrainSpec]:
    """The brains to try, best first, with additional accounts included only by explicit project choice."""
    cfg = settings(ws)
    wanted = chain_setting(ws)
    if wanted:
        return _owners_chain(ws, wanted, cfg)
    main = main_kind(ws)
    chain = [_spec(ws, main, main, "main")]
    items = cfg.get("items") if isinstance(cfg.get("items"), dict) else {}

    for program in PROGRAMS:  # 2. other programs, only with consent
        if program != main and program_path(ws, program) and homestore.consent(program) is True:
            chain.append(_spec(ws, program, program, "backup"))
    for kind in API_KINDS:  # 3. API-key brains, only if added
        cap = _cap(items.get(kind))
        if kind != main and cap is not None:  # a paid backup with no cap is never used
            chain.append(_spec(ws, kind, kind, "api", cap))
    worker = (cfg.get("worker") or {}).get("model") if isinstance(cfg.get("worker"), dict) else None
    if worker:  # 4. an optional bigger local model
        chain.append(BrainSpec("worker", "ollama", "worker", "default", worker))
    legume = cfg.get("legume") if isinstance(cfg.get("legume"), dict) else {}
    if legume.get("enabled", True):  # 5. the caretaker
        chain.append(BrainSpec("legume", "ollama", "legume", "default", legume.get("model")))

    seen = {s.project_entry for s in chain}
    for spec in _owners_chain(ws, enabled_entries(ws), cfg):
        if spec.project_entry not in seen:
            chain.append(replace(spec, role="backup") if spec.role == "main" else spec)
            seen.add(spec.project_entry)

    project_order = cfg.get("project_order")
    wanted = project_order if isinstance(project_order, list) and project_order else _order(ws)
    if wanted:
        rank = {name: i for i, name in enumerate(wanted)}
        chain.sort(key=lambda s: rank.get(s.project_entry, rank.get(s.name, len(wanted))))
    prefer = cfg.get("prefer")
    if prefer:
        chain.sort(key=lambda s: prefer not in (s.name, s.project_entry))
    if not (isinstance(project_order, list) and project_order):  # a dragged order is the user's own and stays as it is
        _sort_backups_by_allowance(chain)
    # The caretaker stays last even when a reorder forgets it: it must never answer while a real brain can.
    chain.sort(key=lambda s: 1 if s.role == "legume" else 0)
    return [s for s in chain if not project_disabled(ws, s)]


def allowance_left(spec: BrainSpec, now: float | None = None) -> int:
    """Percent left of the tightest live window of a subscription brain. Unknown counts as half, so it is neither trusted nor buried."""
    from . import usage

    windows = usage.live_windows(homestore.usage(spec.key), now, model=spec.model)
    return min((usage.percent_left(w["used_percent"]) for w in windows), default=50)


def _sort_backups_by_allowance(chain: list[BrainSpec]) -> None:
    """The first brain is home and stays first. The other subscription accounts follow, most allowance left first.

    Only the slots they already hold are reused, so API, worker and legume brains keep their places.
    """
    slots = [i for i, s in enumerate(chain) if i > 0 and s.kind in PROGRAMS]
    now = time.time()
    ordered = sorted((chain[i] for i in slots), key=lambda s: -allowance_left(s, now))  # stable: ties keep the old order
    for i, spec in zip(slots, ordered):
        chain[i] = spec


def _owners_chain(ws: Workspace, entries: list[str], cfg: dict) -> list[BrainSpec]:
    """The owner's list, in order. Naming a brain is the consent; what can't run here is skipped, never fatal."""
    from . import accounts

    items = cfg.get("items") if isinstance(cfg.get("items"), dict) else {}
    worker = cfg.get("worker") if isinstance(cfg.get("worker"), dict) else {}
    legume_cfg = cfg.get("legume") if isinstance(cfg.get("legume"), dict) else {}
    chain: list[BrainSpec] = []
    for entry in entries:
        name, account = parse_entry(entry)
        spec = None
        if name in PROGRAMS and program_path(ws, name):
            account = account_for(ws, name) if account is None else account
            if account in accounts.all_accounts(name):
                spec = _spec(ws, name, name, "backup", account=account)
        elif name in API_KINDS and _cap(items.get(name)) is not None:
            spec = _spec(ws, name, name, "api", _cap(items.get(name)))
        elif name == "worker" and worker.get("model"):
            spec = BrainSpec("worker", "ollama", "worker", "default", worker["model"])
        elif name == "legume":
            spec = BrainSpec("legume", "ollama", "legume", "default", legume_cfg.get("model"))
        if spec is not None and not project_disabled(ws, spec) and all(s.project_entry != spec.project_entry for s in chain):
            chain.append(spec)
    chain.sort(key=lambda s: 1 if s.role == "legume" else 0)  # the caretaker never answers while a real brain can
    if chain and not chain[0].is_local:
        chain[0] = replace(chain[0], role="main")
    return chain


def project_inventory(ws: Workspace) -> list[BrainSpec]:
    """Configured accounts and brains, including those this project's chain excludes."""
    from . import accounts

    cfg = settings(ws)
    entries = []
    for kind in PROGRAMS:
        installed = program_path(ws, kind)
        entries.extend(_spec(ws, kind, kind, "backup", account=name) for name in accounts.all_accounts(kind)
                       if installed or name != accounts.DEFAULT)
    items = cfg.get("items") if isinstance(cfg.get("items"), dict) else {}
    for kind in API_KINDS:
        cap = _cap(items.get(kind))
        if cap is not None or (ws.config.get("provider") == kind):
            entries.append(_spec(ws, kind, kind, "api", cap))
    worker = (cfg.get("worker") or {}).get("model") if isinstance(cfg.get("worker"), dict) else None
    if worker:
        entries.append(BrainSpec("worker", "ollama", "worker", model=worker))
    legume = cfg.get("legume") if isinstance(cfg.get("legume"), dict) else {}
    entries.append(BrainSpec("legume", "ollama", "legume", model=legume.get("model")))
    return entries


def health(ws: Workspace, spec: BrainSpec, now: float | None = None) -> Health:
    """Can this brain think right now? Uses no allowance: only local checks and remembered failures."""
    from . import legume, presets, usage

    kept_out = presets.refusal(ws, spec)
    if kept_out:
        return Health("off", kept_out)
    now = time.time() if now is None else now
    entry = homestore.cooldown(spec.key, now)
    if spec.kind == "claude_code":
        blocked = usage.claude_block(homestore.usage(spec.key), now, model=spec.model)
        if blocked and (not entry or entry.get("kind") == "limit"):
            label, reset, retry = blocked
            return Health("cooling", f"{label} limit reached" + (" (reset unknown)" if reset is None else ""), retry)
    if entry:
        status = {"auth": "login", "billing": "billing"}.get(entry.get("kind"), "cooling")
        return Health(status, entry.get("message") or entry.get("kind") or "", float(entry["until"]))
    if spec.cap_usd is not None and homestore.spend(spec.key, now) >= spec.cap_usd:
        return Health("over_cap", f"reached its ${spec.cap_usd:g} cap for this month (estimated)")
    if spec.kind in PROGRAMS and not program_path(ws, spec.kind):
        return Health("missing", "isn't installed")
    if spec.kind == "ollama":
        return legume.health(ws, spec)
    return Health("ready")


def describe_health(spec: BrainSpec, state: Health, now: float | None = None) -> str:
    from .accounts import login_command
    from .usage import clock

    if state.status == "ready":
        return "ready"
    if state.status == "cooling" and state.until:
        return f"out until {clock(state.until, now)}"
    if state.status == "login":
        return f"needs sign-in ({login_command(spec.name, spec.account)})"
    if state.status == "billing":
        return "billing problem"
    return state.detail or state.status


def build_provider(ws: Workspace, spec: BrainSpec):
    """Create the provider for a brain. Raises when it can't be built; the router treats that as unavailable."""
    from . import presets
    from .providers import make_provider

    presets.check(ws, spec)
    return make_provider(ws, spec)
