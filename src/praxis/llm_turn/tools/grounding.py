"""Reading the ref's grounding on request: the one tool every agent that answers questions gets.

The always-rules are in the prompt already; what this reads is a rule marked `agent_requested` or
a skill, listed in the prompt by name and description so the agent can tell when one fits.
"""

from langchain.tools import tool

from ..session import Session
from .trace import end, start

EVENT_KEYS = frozenset({"tool", "call", "label", "ok", "note", "errors"})
"""Every key a grounding event may carry. The body read is not one: the ref holds it, and the
name is enough to say which was read."""


def build_grounding_tools(session: Session) -> list:
    @tool
    def load_grounding(name: str) -> str:
        """Read a rule or skill from this model's grounding by its name, as listed under
        'Rules and skills to read when they fit'. Read one before planning an answer it fits."""
        start("load_grounding", name)
        found = session.grounding.find(name)
        if found is None:
            names = ", ".join(f"`{a.name}`" for a in session.grounding.on_request) or "none"
            end("load_grounding", False, errors=[f"no rule or skill named {name!r}"])
            return f"No rule or skill is named {name!r}. These can be read: {names}."
        kind = "rule" if found.kind == "rules" else "skill"
        end("load_grounding", True, note=f"{kind} {found.name}")
        return f"# {kind}: {found.name}\n\n{found.body}"

    return [load_grounding]
