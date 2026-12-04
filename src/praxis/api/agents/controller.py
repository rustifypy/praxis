"""The reads the agents page needs, and the two writes that are not just "put this file there".

Assembling a Run for the browser lives here rather than in `agents/`: it is a screen's shape — the
phases with their artifacts and which one may be edited — and `agents/` should not know a screen
exists. What it does *not* recompute is anything `run.json` already says.
"""

import re
from pathlib import Path

from fastapi import HTTPException

from ...agents import chat, contract, events, layout, runner, state
from ..support import preview as previews
from ..support.preview import FilePreview


def agent_or_404(name: str) -> Path:
    directory = layout.agent_dir(runner.root(), name)
    if not (directory / layout.AGENT_YML).is_file():
        raise HTTPException(404, f"no agent named {name!r}")
    return directory


def run_or_404(directory: Path, run_id: str) -> tuple[Path, state.RunState]:
    run = layout.run_dir(directory, run_id)
    current = state.read(run)
    if current is None:
        raise HTTPException(404, f"no run {run_id!r}")
    return run, current


def definition_files(directory: Path) -> list[str]:
    """Every file the Agent's definition is made of. `runs/` is not among them — `layout.writable`
    is the one place that draws that line, and this asks it rather than filtering by name."""
    found = []
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        relative = str(path.relative_to(directory))
        if not layout.writable(relative):
            found.append(relative)
    return sorted(found)


def editable_phase(current: state.RunState) -> str:
    """The one Phase whose output may be edited right now, or `""`.

    Only while the Run is paused at that Phase's **Gate**, which is the Phase immediately before
    the one about to run. Editing an earlier Phase's output while a later Phase is running would
    produce an inconsistency nothing would ever surface — the Phase would already have read the
    old bytes.
    """
    if current.status != "paused" or current.waiting != "gate":
        return ""
    names = [p.dir_name for p in current.phases]
    if current.current not in names:
        return ""
    at = names.index(current.current)
    return names[at - 1] if at else ""


def run_detail(directory: Path, run_id: str) -> dict:
    run, current = run_or_404(directory, run_id)
    # What each Phase is *meant* to do, from the definition as it is now. A Phase renamed or
    # deleted since this Run began has no plan, and is shown with what the Run recorded alone.
    agent, _ = contract.load(directory)
    plans = {phase.dir_name: _plan(phase) for phase in (agent.phases if agent else [])}
    phases = []
    for record in current.phases:
        phases.append(
            {
                **record.model_dump(),
                # What is actually on disk, which is not always what was declared: a Phase can
                # fail after its model call succeeded, and the difference is the reason.
                "output": _names(layout.phase_output(run, record.dir_name)),
                "scratch": _names(layout.phase_scratch(run, record.dir_name)),
                "plan": plans.get(record.dir_name),
            }
        )
    return {
        **current.model_dump(exclude={"phases"}),
        "phases": phases,
        "brief": _text(run / layout.BRIEF_MD),
        "editable": editable_phase(current),
    }


def _plan(phase: contract.Phase) -> dict:
    """A Phase as a person reading a Run needs it: what it is for, what it reads, what it owes.

    The title and purpose are lifted from its `CONTEXT.md` — the first heading and the first
    paragraph after it — because that is the sentence its author wrote for exactly this. Nothing
    is generated: a Phase whose prose is all lists has no purpose line, and says less.

    A heading is peeled off its block rather than skipping the block, because `## Goal` with its
    paragraph on the very next line is one block and that paragraph is usually the purpose.
    """
    title, purpose = "", ""
    for block in phase.prose.strip().split("\n\n"):
        block = block.strip()
        if block.startswith("#"):
            heading, _, block = block.partition("\n")
            block = block.strip()
            if not title:
                title = heading.lstrip("#").strip()
                # "Phase 01_pull — extract stock" says the folder name twice on a page that
                # already shows it. What is left is the author's own name for the step.
                title = re.sub(
                    rf"^(phase\s+)?{re.escape(phase.dir_name)}\s*[—–:-]*\s*", "", title, flags=re.I
                )
                title = title[:1].upper() + title[1:]
        # A list item, numbered or not, is never the purpose: it is one of several steps.
        if block and not re.match(r"(#|[-*|]|```|\d+[.)]\s)", block):
            # A sentence that introduces a list ("…and extract:") is cut off without it, so its
            # first few bullets come along, joined into the one line a summary has room for.
            lead, items = [], []
            for line in block.splitlines():
                text = line.strip()
                if text.startswith(("-", "*")):
                    # A bullet ends in its list's own glue (", and") and may carry markdown bold;
                    # neither survives being joined into one line.
                    item = text.lstrip("-* ").replace("**", "").strip()
                    items.append(re.sub(r"[,;.]?\s*\b(and|or)?\s*[,;.]?$", "", item).strip())
                elif not items:
                    lead.append(text)
            purpose = " ".join(lead).replace("**", "")
            if purpose.endswith(":") and items:
                purpose = f"{purpose} {'; '.join(items[:4])}" + ("; …" if len(items) > 4 else ".")
            break
    if phase.spec.kind == "script":
        purpose = purpose or f"Runs {phase.spec.script} in the sandbox, with no model."
    return {
        "kind": phase.spec.kind,
        "review": phase.spec.review,
        "tools": list(phase.spec.tools),
        "inputs": [
            {"kind": declared.kind, "path": declared.path} for declared in phase.spec.inputs
        ],
        "outputs": list(phase.spec.outputs),
        "may_be_empty": list(phase.spec.may_be_empty),
        "queries": list(phase.spec.queries),
        "scripts": list(phase.spec.scripts),
        "title": title,
        "purpose": purpose[:600],
    }


def artifact_preview(run: Path, current: state.RunState, path: str) -> FilePreview:
    """The head of one Phase output, with every row counted.

    Counted here and not in the shared parser, because this file is on local disk and the whole
    of it is cheap to walk; a chat's file is over HTTP and only its head is fetched.
    """
    target = artifact(run, current, path, writing=False)
    if not previews.readable(path):
        return previews.NONE.model_copy(update={"bytes": target.stat().st_size})
    size = target.stat().st_size
    with target.open("rb") as handle:
        head = handle.read(previews.PREVIEW_BYTES)
    shown = previews.parse(path, head, size)
    if shown.kind == "table":
        with target.open("rb") as handle:
            lines = sum(1 for line in handle if line.strip())
        shown.rows_total = max(lines - 1, 0)
    return shown


def run_summaries(directory: Path) -> list[dict]:
    found = []
    for run_id in layout.run_ids(directory):
        current = state.read(layout.run_dir(directory, run_id))
        if current is None:
            continue
        found.append(current.model_dump(exclude={"phases"}) | {"phase_count": len(current.phases)})
    return found


def agent_detail(name: str) -> dict:
    directory = agent_or_404(name)
    agent, report = contract.load(directory)
    phases = []
    if agent is not None:
        phases = [
            {
                "dir_name": phase.dir_name,
                "number": phase.number,
                **phase.spec.model_dump(),
                # Rendered as declared, so a refusal names what the author wrote.
                "inputs": [
                    {"kind": declared.kind, "path": declared.path} for declared in phase.spec.inputs
                ],
            }
            for phase in agent.phases
        ]
    return chat.summary(name) | {"phases_detail": phases, "files": definition_files(directory)}


def write_file(directory: Path, path: str, text: str) -> dict:
    """Write one definition file, then re-check the Agent.

    The same two refusals the authoring agent gets, in the same words: `layout.writable` decides
    what a definition file is, and `contract.load` decides whether the Agent still runs. A route
    that spelled either itself would be a second answer to a question with one.
    """
    if refusal := layout.writable(path):
        raise HTTPException(400, refusal)
    target = directory / path
    if not layout.contained(directory, target):
        raise HTTPException(400, f"{path} resolves outside the agent folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    _, report = contract.load(directory)
    return {"path": path, "ok": report.ok, "errors": report.errors, "warnings": report.warnings}


def artifact(run: Path, current: state.RunState, path: str, *, writing: bool) -> Path:
    """One of a Run's files, refused unless it is in a Phase's `output/` — and, for a write,
    unless that Phase is the one at the **Gate**.

    Reads are open across the Run because reading is how someone understands what happened.
    Writing is the paper's "every output is an edit surface" and is deliberately narrow: the
    surface exists for the moment before the next Phase reads it, and not afterwards.
    """
    target = run / path
    if not layout.contained(run, target):
        raise HTTPException(400, f"{path} resolves outside the run folder")
    parts = path.split("/")
    if len(parts) < 3 or parts[1] != layout.OUTPUT:
        raise HTTPException(400, f"{path} is not a phase's output — expected NN_name/output/<file>")
    if writing:
        allowed = editable_phase(current)
        if not allowed:
            raise HTTPException(409, "this run is not paused at a gate, so nothing is editable")
        if parts[0] != allowed:
            # Two different refusals, because the two are not the same mistake and a person who
            # is told the wrong one goes looking in the wrong place. Editing an *earlier* Phase's
            # output is too late — the Phase after it has read those bytes. Editing a *later*
            # one is too early: it has not run, so there is nothing there to edit.
            names = [p.dir_name for p in current.phases]
            asked = names.index(parts[0]) if parts[0] in names else len(names)
            reason = (
                f"{parts[0]} has not run yet, so it has no output to edit"
                if asked > names.index(allowed)
                else f"{parts[0]} has already been read by the phase after it"
            )
            raise HTTPException(409, f"only {allowed}'s output may be edited now — {reason}")
    elif not target.is_file():
        raise HTTPException(404, f"{path} is not there")
    return target


def run_events(directory: Path, run_id: str) -> list[dict]:
    run, _ = run_or_404(directory, run_id)
    return events.read(run)


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir() if p.is_file()) if directory.is_dir() else []


def _text(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""
