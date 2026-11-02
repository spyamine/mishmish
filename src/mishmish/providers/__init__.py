from __future__ import annotations

from ..workspace import Workspace, WorkspaceError
from .base import Provider, Step, ToolCall

PROVIDERS = ("anthropic", "openai", "codex")


def make_provider(ws: Workspace) -> Provider:
    cfg = ws.config
    name = cfg["provider"]
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        opts = cfg["anthropic"]
        if opts.get("auth") == "oauth":
            import anthropic

            from ..auth import anthropic_profile_exists

            profile = opts.get("profile") or "mishmish"
            if not anthropic_profile_exists(profile):
                raise WorkspaceError(f"Not signed in to Claude (profile {profile!r}). Run `mishmish auth`.")
            client = anthropic.Anthropic(profile=profile)  # explicit profile beats any ANTHROPIC_API_KEY in env
            return AnthropicProvider(None, cfg["model"], cfg["max_tokens"], opts, client=client)
        key = ws.credential("anthropic_api_key")
        if not key:
            raise WorkspaceError("No Anthropic API key. Run `mishmish auth` or set ANTHROPIC_API_KEY.")
        return AnthropicProvider(key, cfg["model"], cfg["max_tokens"], opts)
    if name == "openai":
        from .openai_provider import OpenAIProvider

        key = ws.credential("openai_api_key")
        if not key and not cfg["openai"].get("base_url"):
            raise WorkspaceError("No OpenAI API key. Run `mishmish auth` or set OPENAI_API_KEY.")
        return OpenAIProvider(key or "not-needed", cfg["model"], cfg["max_tokens"], cfg.get("openai"))
    if name == "codex":
        from ..auth import CODEX_INSTALL, codex_path
        from .codex_backend import CodexBackend

        if not codex_path(cfg["codex"].get("command") or "codex"):
            raise WorkspaceError(CODEX_INSTALL)
        return CodexBackend(ws)
    raise WorkspaceError(f"Unknown provider {name!r}. Choose one of: {', '.join(PROVIDERS)}")


__all__ = ["Provider", "Step", "ToolCall", "make_provider", "PROVIDERS"]
