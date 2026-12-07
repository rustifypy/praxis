"""An Agent as the canvas draws it: blocks, the files they write, and which block reads which.

Nothing here is stored. Every block is a `phases/NN_name/` folder and every input it declares is
one edge here — so the canvas is a view of the folder and cannot disagree with it. An edge from
another Phase is drawn as a connector; one from the Brief or a **Reference** file is written in
the block that reads it, because those are not steps and drawing them as blocks put things on
the canvas that never run. Positions are the browser's: they follow from the order and carry no
meaning, while what an edge means is decided here and nowhere else.

**A Phase that does not parse is still a block.** `contract.load` leaves it out of
`Agent.phases`, which is right for running and wrong for drawing: the block someone just broke
is the one they need to see, carrying the errors that name it. Such a block has no settings and
no connectors, because the file that would declare them is what failed.
"""

import re
from pathlib import Path

from ...agents import contract, layout, structure


def heading(dir_name: str, prose: str) -> tuple[str, str]:
    """A Phase's own name for itself and the sentence saying what it is for, from its prose.

    The first heading and the first paragraph after it, because that is what its author wrote for
    exactly this. Nothing is generated: prose that is all lists has no purpose line, and says less.
    A heading is peeled off its block rather than skipping the block, because `## Goal` with its
    paragraph on the very next line is one block and that paragraph is usually the purpose.
    """
    title, purpose = "", ""
    for block in prose.strip().split("\n\n"):
        block = block.strip()
        if block.startswith("#"):
            first, _, block = block.partition("\n")
            block = block.strip()
            if not title:
                title = first.lstrip("#").strip()
                # "Phase 01_pull — extract stock" says the folder name twice on a page that
                # already shows it. What is left is the author's own name for the step; a number
                # alone ("Phase 01: Pull") is the same repetition.
                number = layout.phase_number(dir_name)
                folder = re.escape(dir_name) + (rf"|0*{number}" if number is not None else "")
                title = re.sub(
                    rf"^(phase\s+)?({folder})(?!\w)\s*[—–:.-]*\s*", "", title, flags=re.I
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
                    items.append(re.sub(r"[\s,;.]*(?:\b(?:and|or))?[\s,;.]*$", "", item))
                elif not items:
                    lead.append(text)
            purpose = " ".join(lead).replace("**", "")
            if purpose.endswith(":") and items:
                purpose = f"{purpose} {'; '.join(items[:4])}" + ("; …" if len(items) > 4 else ".")
            break
    return title, purpose[:600]


def prose_of(folder: Path) -> str:
    """A Phase's `CONTEXT.md`, read from disk rather than from `Phase.prose`.

    A Phase that did not parse has no `Phase` at all, and still has a name worth showing.
    """
    context = folder / layout.CONTEXT_MD
    return context.read_text() if context.is_file() else ""


def graph(directory: Path, agent: contract.Agent | None, report: contract.Report) -> dict:
    """The blocks and connectors of the Agent at `directory`, in execution order.

    Takes what `contract.load` returned rather than loading again: the caller has just loaded it
    to say whether the Agent runs, and the canvas has to agree with that answer.
    """
    parsed = {phase.dir_name: phase for phase in (agent.phases if agent else [])}
    folders = layout.phase_dirs(directory)
    declared_by = {dir_name: phase.spec.outputs for dir_name, phase in parsed.items()}

    phases, edges = [], []
    for dir_name in folders:
        number = layout.phase_number(dir_name)
        assert number is not None  # `phase_dirs` returned it, so it parsed
        phase = parsed.get(dir_name)
        title, purpose = heading(dir_name, prose_of(layout.phases_dir(directory) / dir_name))
        # Every line `load` wrote about a Phase starts with its folder name; that prefix is how a
        # message finds its block, and what is left over is about the Agent as a whole.
        mine = (f"{dir_name}:", f"{dir_name}/", f"{dir_name} ")
        block = {
            "id": dir_name,
            "number": number,
            "title": title,
            "purpose": purpose,
            "errors": [line for line in report.errors if line.startswith(mine)],
            "warnings": [line for line in report.warnings if line.startswith(mine)],
            # False when its phase.yml does not parse: the block is drawn from the folder name
            # alone, with its errors, and nothing else is known about it.
            "parsed": phase is not None,
        }
        phases.append(block)
        if phase is None:
            continue
        spec = phase.spec
        block |= {
            "review": spec.review,
            "tools": list(spec.tools),
            "queries": list(spec.queries),
            "scripts": list(spec.scripts),
            "outputs": [
                {"file": name, "may_be_empty": name in spec.may_be_empty} for name in spec.outputs
            ],
        }
        for declared in spec.inputs:
            if declared.kind == "reference":
                source = f"ref:{declared.path}"
                edges.append(_edge(source, dir_name, declared.path, declared, ""))
                continue
            problem = contract.working_problem(number, declared.path, set(folders), declared_by)
            head, _, rest = declared.path.partition("/")
            if head == layout.BRIEF_MD:
                source, file = "brief", head
            else:
                # `01_pull/output/x.csv` is the port `x.csv` on block `01_pull`. A source that is
                # not a block on this canvas leaves the connector dangling, with the reason.
                source = head if head in folders else ""
                file = rest.removeprefix(f"{layout.OUTPUT}/")
            edges.append(_edge(source, dir_name, file, declared, problem))

    # Which blocks an output may be wired into, asked of the rule `load` enforces. Every output
    # of a Phase has the same answer, so it is said once per block.
    for block in phases:
        block["feeds"] = [
            other["id"]
            for other in phases
            if not contract.may_read(other["number"], f"{block['id']}/{layout.OUTPUT}/x")
        ]

    return {
        "phases": phases,
        "edges": edges,
        "errors": [line for line in report.errors if not line.startswith(_prefixes(phases))],
        "warnings": [line for line in report.warnings if not line.startswith(_prefixes(phases))],
        # Why blocks cannot be inserted or moved right now — a Run that is going or
        # paused runs the folders by name. Empty when they can.
        "held": structure.active_runs(directory),
    }


def _edge(source: str, target: str, file: str, declared: contract.Input, problem: str) -> dict:
    return {
        "id": f"{source or '?'}→{target}:{declared.path}",
        "source": source,
        "target": target,
        "file": file,
        "kind": declared.kind,
        # As written in phase.yml, so a connector can be removed even when it names no block.
        "path": declared.path,
        "problem": problem,
    }


def _prefixes(phases: list[dict]) -> tuple[str, ...]:
    return tuple(f"{block['id']}{end}" for block in phases for end in (":", "/", " ")) or ("\0",)
