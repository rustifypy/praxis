"""An Agent's definition files: making an Agent, and listing, reading, writing and deleting its
files. The one place they are written, by the agent chat's tools and the HTTP routes alike.

Every refusal is asked here and nowhere else, so the model and a person editing by hand are
refused for the same things in the same words.

A refusal is a value, never an exception: a `Refusal` with a kind the routes turn into a
status, and a sentence the tools hand the model as it is. A write and a delete answer with
`contract.load`'s report, so nothing can write a file without re-checking the Agent.

What this does not know, by design: which chat is asking (the tools check that) and which ref a
new Agent is made on (each caller resolves it and passes it in).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from ..modelstore.client import StoreError, open_store
from . import contract, layout, revise


@dataclass(frozen=True)
class Refusal:
    """Why nothing was written. `kind` is what a route answers: `bad` (400), `missing` (404),
    `conflict` (409)."""

    kind: Literal["bad", "missing", "conflict"]
    reason: str


def create(root: Path, name: str, title: str, ref: str, description: str = "") -> Refusal | Path:
    """A new Agent's folder: `phases/`, `_config/`, `agent.yml` and `CONTEXT.md`.

    It has no phases. An Agent with an invented `01_something` would be a guess at the work, and
    the authoring conversation exists to ask instead. `ref` is the ref it is made on, written by
    name and never blank, so moving the default never moves the Agent.
    """
    if name in layout.RESERVED:
        return Refusal("bad", f"{name!r} is reserved")
    if not layout.AGENT_NAME.match(name):
        return Refusal(
            "bad", f"{name!r} cannot be an agent name — lower case letters, digits and hyphens only"
        )
    directory = layout.agent_dir(root, name)
    if directory.exists():
        return Refusal("conflict", f"{name} already exists")
    (directory / layout.PHASES).mkdir(parents=True)
    (directory / layout.CONFIG).mkdir(exist_ok=True)
    (directory / layout.AGENT_YML).write_text(
        f"title: {title}\n"
        + (f"description: {description}\n" if description else "")
        + f"ref: {ref}\n"
    )
    opening = description or "What this agent is for, and how its phases fit."
    (directory / layout.CONTEXT_MD).write_text(f"# {title}\n\n{opening}\n")
    return directory


def files(directory: Path) -> list[str]:
    """Every file the definition is made of, in path order. `runs/` and the chat's id are not
    among them; `layout.writable` draws that line, and this asks it."""
    found = (str(path.relative_to(directory)) for path in directory.rglob("*") if path.is_file())
    return sorted(path for path in found if not layout.writable(path))


def read(directory: Path, path: str) -> Refusal | str:
    if refusal := layout.writable(path):
        return Refusal("bad", refusal)
    target = directory / path
    # Resolved as well as checked as text: a symlink inside the folder can point out of it.
    if not layout.contained(directory, target) or not target.is_file():
        return Refusal("missing", f"{path} is not there")
    return target.read_text(errors="replace")


async def write(directory: Path, path: str, text: str) -> Refusal | contract.Report:
    """Write one file, the whole of it, then re-check the Agent.

    `agent.yml` may name another ref only once the store says the ref it names was deleted, the
    same rule as choosing another ref on the Agent's page. A store that cannot be reached, or none
    configured, has not said so, and the write is refused.
    """
    if refusal := layout.writable(path):
        return Refusal("bad", refusal)
    target = directory / path
    # Checked even though `writable` refused `..` already: the string rule and the resolved path
    # are two different questions, and a symlink inside the folder answers them differently.
    if not layout.contained(directory, target):
        return Refusal("bad", f"{path} resolves outside the agent folder")
    moved = revise.moved_ref(directory, text) if path == layout.AGENT_YML else None
    if moved is not None:
        was, now = moved
        try:
            async with await open_store() as store:
                await store.resolve(was)
            gone = False
        except StoreError as exc:
            gone = exc.missing
        except httpx.RequestError:
            gone = False
        if not gone:
            return Refusal(
                "conflict",
                f"agent.yml names the ref `{was}`, and an Agent stays on the ref it was made on; "
                f"`{now or 'no ref'}` was not written. Choose another ref on the agent's page "
                f"only once `{was}` is deleted.",
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return contract.load(directory)[1]


def delete(directory: Path, path: str) -> Refusal | contract.Report:
    """Delete one file, then re-check the Agent. A folder left empty goes too: an empty
    `NN_name/` is a phase with no contract, and `contract.load` would refuse the whole Agent."""
    if refusal := layout.writable(path):
        return Refusal("bad", refusal)
    # Every Agent has one, and one written again from nothing could name any ref it liked.
    if path == layout.AGENT_YML:
        return Refusal(
            "bad", f"{path} is what makes this an agent, so it is rewritten, never deleted"
        )
    target = directory / path
    if not layout.contained(directory, target) or not target.is_file():
        return Refusal("missing", f"{path} is not there, so nothing was deleted")
    target.unlink()
    if not any(target.parent.iterdir()):
        target.parent.rmdir()
    return contract.load(directory)[1]
