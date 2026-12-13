from __future__ import annotations

from ..workspace import DEFAULT_MODELS, Workspace, WorkspaceError
from .base import Provider, Step, ToolCall

PROVIDERS = ("anthropic", "openai", "codex", "claude_code")


def _spend_tracker(spec, ws: Workspace):
    """Remembers how full the context was, and adds up estimated spend for capped API brains (an estimate, so setup also
    suggests a limit in the vendor's console)."""
    if spec is None:
        return None
    from .. import homestore
    from ..brains import DEFAULT_PRICE, settings

    item = (settings(ws).get("items") or {}).get(spec.kind) or {}
    price = {**DEFAULT_PRICE, **(item.get("price") if isinstance(item.get("price"), dict) else {})}
    window = item.get("context_window") if isinstance(item.get("context_window"), int) else None

    def record(input_tokens: int, output_tokens: int) -> None:
        if input_tokens:
            homestore.save_context(spec.context_key, input_tokens + output_tokens,
                                   window or (200_000 if spec.kind == "anthropic" else None))
        if spec.cap_usd is not None:
            homestore.add_spend(spec.key, (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000)

    return record


def make_provider(ws: Workspace, spec=None) -> Provider:
    """Build a brain. `spec` is one brain of the chain; without it, the one the workspace names."""
    cfg = ws.config
    name = spec.kind if spec is not None else cfg["provider"]
    model = spec.model if spec is not None else cfg["model"]
    if name == "ollama":
        from ..brains import ollama_url
        from .openai_provider import OpenAIProvider

        if not model:
            raise WorkspaceError("No local model is set up. Run `mishmish brain add legume`.")
        options = {"base_url": f"{ollama_url(ws)}/v1", "max_history_chars": 20000, "timeout": 180}
        return OpenAIProvider("ollama", model, 2048, options, on_usage=_spend_tracker(spec, ws))
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        model = model or DEFAULT_MODELS["anthropic"]
        opts = cfg["anthropic"]
        on_usage = _spend_tracker(spec, ws)
        if opts.get("auth") == "oauth":
            import anthropic

            from ..auth import anthropic_profile_exists

            profile = opts.get("profile") or "mishmish"
            if not anthropic_profile_exists(profile):
                raise WorkspaceError(f"Not signed in to Claude (profile {profile!r}). Run `mishmish auth`.")
            client = anthropic.Anthropic(profile=profile)  # explicit profile beats any ANTHROPIC_API_KEY in env
            return AnthropicProvider(None, model, cfg["max_tokens"], opts, client=client, on_usage=on_usage)
        key = ws.credential("anthropic_api_key")
        if not key:
            raise WorkspaceError("No Anthropic API key. Run `mishmish auth` or set ANTHROPIC_API_KEY.")
        return AnthropicProvider(key, model, cfg["max_tokens"], opts, on_usage=on_usage)
    if name == "openai":
        from .openai_provider import OpenAIProvider

        key = ws.credential("openai_api_key")
        if not key and not cfg["openai"].get("base_url"):
            raise WorkspaceError("No OpenAI API key. Run `mishmish auth` or set OPENAI_API_KEY.")
        return OpenAIProvider(key or "not-needed", model or DEFAULT_MODELS["openai"], cfg["max_tokens"], cfg.get("openai"),
                              on_usage=_spend_tracker(spec, ws))
    if name == "codex":
        from ..auth import CODEX_INSTALL, codex_path
        from .codex_backend import CodexBackend

        if not codex_path(cfg["codex"].get("command") or "codex"):
            raise WorkspaceError(CODEX_INSTALL)
        return CodexBackend(ws, spec=spec)
    if name == "claude_code":
        from . import claude_code

        return claude_code.make(ws, spec)
    raise WorkspaceError(f"Unknown provider {name!r}. Choose one of: {', '.join(PROVIDERS)}")


__all__ = ["Provider", "Step", "ToolCall", "make_provider", "PROVIDERS"]
