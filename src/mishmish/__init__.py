"""minion-monster: a tiny, portable agent harness that lives inside your project."""

from __future__ import annotations

from pathlib import Path

from .agent import Agent, Event
from .tools import Tool, ToolBox, ToolResult
from .workspace import Workspace, WorkspaceError

__version__ = "0.1.0"


class Mishmish:
    """Programmatic access, e.g. from your own code inside the host project.

        from mishmish import Mishmish
        bob = Mishmish.load()          # finds ./.mishmish (or $MISHMISH_HOME)
        print(bob.ask("What's in the TODO file?"))
    """

    def __init__(self, workspace: Workspace, agent: Agent | None = None):
        self.workspace = workspace
        self.agent = agent or Agent(workspace)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Mishmish":
        return cls(Workspace.load(path))

    @property
    def name(self) -> str:
        return self.workspace.name

    def ask(self, text: str, session_id: str = "api", on_event=None) -> str:
        return self.agent.run(text, session_id=session_id, channel="python-api", on_event=on_event)


__all__ = ["Mishmish", "Agent", "Event", "Tool", "ToolBox", "ToolResult", "Workspace", "WorkspaceError", "__version__"]
