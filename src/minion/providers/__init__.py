from __future__ import annotations

from ..workspace import Workspace, WorkspaceError
from .base import Provider, Step, ToolCall

PROVIDERS = ("anthropic", "openai")


def make_provider(ws: Workspace) -> Provider:
    cfg = ws.config
    name = cfg["provider"]
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        key = ws.credential("anthropic_api_key")
        if not key:
            raise WorkspaceError("No Anthropic API key. Run `minion auth` or set ANTHROPIC_API_KEY.")
        return AnthropicProvider(key, cfg["model"], cfg["max_tokens"], cfg.get("anthropic"))
    if name == "openai":
        from .openai_provider import OpenAIProvider

        key = ws.credential("openai_api_key")
        if not key and not cfg["openai"].get("base_url"):
            raise WorkspaceError("No OpenAI API key. Run `minion auth` or set OPENAI_API_KEY.")
        return OpenAIProvider(key or "not-needed", cfg["model"], cfg["max_tokens"], cfg.get("openai"))
    raise WorkspaceError(f"Unknown provider {name!r}. Choose one of: {', '.join(PROVIDERS)}")


__all__ = ["Provider", "Step", "ToolCall", "make_provider", "PROVIDERS"]
