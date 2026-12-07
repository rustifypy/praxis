"""Inserting and moving a Phase: renaming folders, which is how an Agent is reordered.

The numbering of `phases/NN_name/` *is* the execution order (`docs/adr/0006`), so every one of
these is a set of folder renames, and a rename is only half of it: a `working:` path names the
folder, and so does the prose — a `CONTEXT.md` that says "read `02_stockouts/output/spells.csv`"
is an instruction the model follows. So a rename rewrites every mention of the old folder name in
the Agent's text files, at once, and says which files it touched before it touches them.

**Every change is proposed before it is applied**, by the same function. `propose` is what the
canvas shows in its confirm sheet; `apply` proposes again under the Agent's lock and refuses if
the proposal carries a refusal. Nothing is decided twice, so the sheet cannot show one plan while
another one lands.

**Refused while a Run is running or paused.** A Run fixes its Phase list from the folders when it
begins (`state.begin`) and `runner.advance` finds the next Phase by folder name — a Run whose
current folder was renamed away would find no Phase and report itself done. A finished or failed
Run is a record of the folders as they were and is left as it is.
"""

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from . import contract, layout, revise, runner, state

# What a rename rewrites. Text a person or the authoring agent wrote, never a Run's record.
TEXT = (".md", ".py", ".yml", ".yaml", ".json", ".txt", ".sql")
NAME = re.compile(r"^[a-z0-9][a-z0-9_]*$")


class Restructure(BaseModel):
    """One change to the order. `at` is the 1-based position the Phase ends up at."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["insert", "move"]
    # The folder moved.
    phase: str = ""
    at: int = 0
    # A new Phase's name, the part after `NN_`.
    name: str = ""


class Rename(BaseModel):
    old: str
    new: str


class Proposal(BaseModel):
    """What a change will do, in full. `refused` non-empty means it will do nothing."""

    order: list[str] = []
    renames: list[Rename] = []
    created: str = ""
    # Agent-relative files whose text names a renamed folder, rewritten to the new name.
    rewritten: list[str] = []
    refused: list[str] = []


def active_runs(directory: Path) -> list[str]:
    """Why the order cannot change now: one line per Run that is running or paused."""
    lines = []
    for run_id in layout.run_ids(directory):
        current = state.read(layout.run_dir(directory, run_id))
        if current is not None and current.status in ("running", "paused"):
            at = f" at {current.current}" if current.current else ""
            lines.append(
                f"run {run_id} is {current.status}{at} — finish or delete it before "
                "changing the order, since it runs the folders by name"
            )
    return lines


def propose(directory: Path, change: Restructure) -> Proposal:
    proposal = Proposal(refused=active_runs(directory))
    current = layout.phase_dirs(directory)
    # (folder it is now, or "" for the new one; the name after `NN_`)
    order = [(dir_name, dir_name.split("_", 1)[1]) for dir_name in current]
    position = change.at - 1

    if change.op == "insert":
        name = change.name.strip().lower().replace(" ", "_").replace("-", "_")
        if not NAME.match(name):
            proposal.refused.append(
                f"{change.name!r} cannot name a phase — lowercase letters, digits and _ only"
            )
        if any(taken == name for _, taken in order):
            proposal.refused.append(f"a phase is already called {name}")
        if not 0 <= position <= len(order):
            proposal.refused.append(f"position {change.at} is outside 1–{len(order) + 1}")
        order.insert(max(0, min(position, len(order))), ("", name))
    else:
        if change.phase not in current:
            proposal.refused.append(f"{change.phase} is not a phase of this agent")
            return proposal
        moving = order.pop(current.index(change.phase))
        if not 0 <= position <= len(order):
            proposal.refused.append(f"position {change.at} is outside 1–{len(order) + 1}")
        order.insert(max(0, min(position, len(order))), moving)

    width = max(2, len(str(len(order))))
    new = [f"{at:0{width}d}_{name}" for at, (_, name) in enumerate(order, start=1)]
    proposal.order = new
    renamed = {old: fresh for (old, _), fresh in zip(order, new, strict=True) if old}
    proposal.renames = [Rename(old=o, new=n) for o, n in renamed.items() if o != n]
    proposal.created = next((n for (old, _), n in zip(order, new, strict=True) if not old), "")

    agent, _ = contract.load(directory)
    for phase in agent.phases if agent else []:
        for declared in phase.spec.inputs:
            head = declared.path.split("/", 1)[0]
            if declared.kind == "working" and head in renamed and phase.dir_name in renamed:
                # Only a move can put a reader before what it reads; checked on the new numbers.
                reader, source = renamed[phase.dir_name], renamed[head]
                problem = contract.may_read(layout.phase_number(reader), f"{source}/x")
                if problem:
                    proposal.refused.append(
                        f"{phase.dir_name} reads {declared.path}, so it cannot run before {head}"
                    )

    moved = {r.old: r.new for r in proposal.renames}
    mentioning = _pattern(list(moved))
    if mentioning:
        for path in _text_files(directory):
            if mentioning.search(path.read_text(errors="replace")):
                proposal.rewritten.append(path.relative_to(directory).as_posix())
    return proposal


def apply(directory: Path, change: Restructure) -> Proposal:
    """Make the change, under the Agent's lock so no Run starts halfway through a rename.

    Raises `runner.Busy` if a Run holds the lock, and `revise.Refused` if the proposal refuses.
    """
    with runner.hold(directory):
        proposal = propose(directory, change)
        if proposal.refused:
            raise revise.Refused(proposal.refused)
        phases = layout.phases_dir(directory)

        moved = {r.old: r.new for r in proposal.renames}
        mentioning = _pattern(list(moved))
        if mentioning:
            for path in _text_files(directory):
                text = path.read_text(errors="replace")
                rewritten = mentioning.sub(lambda m: moved[m.group(0)], text)
                if rewritten != text:
                    path.write_text(rewritten)

        # Through a temporary name each, because a swap renames a folder onto one still there.
        for at, rename in enumerate(proposal.renames):
            (phases / rename.old).rename(phases / f".moving-{at}")
        for at, rename in enumerate(proposal.renames):
            (phases / f".moving-{at}").rename(phases / rename.new)

        if proposal.created:
            here = phases / proposal.created
            here.mkdir()
            name = proposal.created.split("_", 1)[1]
            title = name.replace("_", " ").capitalize()
            # Written out rather than left empty: the default is the Gate, and a new Phase's file
            # should show the setting someone is most likely to change.
            (here / layout.PHASE_YML).write_text("review: required\n")
            (here / layout.CONTEXT_MD).write_text(f"# {title}\n\nWhat this phase is for.\n")
        return proposal


def _pattern(dir_names: list[str]) -> re.Pattern | None:
    """A folder name as a whole word: `01_pull` in `01_pull/output/x.csv` and in prose, but not
    inside `101_pull` or `01_pulled`. Longest first, so one name that prefixes another loses."""
    if not dir_names:
        return None
    names = "|".join(re.escape(n) for n in sorted(dir_names, key=len, reverse=True))
    return re.compile(rf"(?<![\w.-])(?:{names})(?![\w-])")


def _text_files(directory: Path) -> list[Path]:
    """The Agent's definition as text. Never `runs/`, the chat id or the lock: those are records."""
    found = []
    for path in sorted(directory.rglob("*")):
        parts = path.relative_to(directory).parts
        if parts[0] in (layout.RUNS, layout.CHAT_JSON, layout.LOCK):
            continue
        if path.is_file() and path.suffix in TEXT:
            found.append(path)
    return found
