"""Changing one Phase's `phase.yml` a field at a time, the way the canvas asks — comments kept.

A person who wrote a comment in `phase.yml` meant it to stay, so the file is edited round-trip
with `ruamel.yaml` rather than parsed and dumped: the fields this change names are rewritten and
every other line, comment and quote stays as it was written.

**A refused change writes nothing.** The new text is checked against `PhaseSpec` — the same
model `contract.load` reads it with — before it is returned, and a connection is checked against
`contract.may_read`, the ordering rule `load` enforces. So the canvas cannot produce a
`phase.yml` the contract would reject for a reason the canvas could have seen. What it *can*
produce is an Agent that does not run yet — a model Phase with no `CONTEXT.md`, a script that is
not written — because that is the normal state of one being built, and `load` says so after.

Two refusals are this module's own, because only a change can break them: an output may not be
removed while a later Phase reads it, and a connection must name a file the earlier Phase
declares, since only `output/` is handed to the next Phase.
"""

from io import StringIO
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from . import contract, layout


class Change(BaseModel):
    """What to change. An absent field is left as it is; a list given replaces the list."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["model", "script"] | None = None
    review: Literal["required", "none"] | None = None
    tools: list[Literal["query", "python"]] | None = None
    # The `.py` a script Phase runs. Required when switching a Phase to `kind: script`.
    script: str | None = None
    outputs: list[str] | None = None
    may_be_empty: list[str] | None = None
    # Inputs to add and to remove, by value. Added at the end; adding one already there, or
    # removing one that is not, changes nothing — so a retried request is harmless.
    connect: list[contract.Input] = []
    disconnect: list[contract.Input] = []


class Refused(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def revise(directory: Path, dir_name: str, change: Change) -> str:
    """The text `phases/<dir_name>/phase.yml` should have after `change`, or `Refused`."""
    number = layout.phase_number(dir_name)
    path = layout.phases_dir(directory) / dir_name / layout.PHASE_YML
    if number is None or not path.is_file():
        raise Refused([f"{dir_name} is not a phase of this agent"])

    # The other Phases as they parse now: who reads an output, and what an earlier Phase declares.
    agent, _ = contract.load(directory)
    parsed = {phase.dir_name: phase for phase in (agent.phases if agent else [])}

    yaml = YAML()
    yaml.preserve_quotes = True
    # The shape every phase.yml here is written in: `inputs:` then `  - working: …`.
    yaml.indent(mapping=2, sequence=4, offset=2)
    try:
        data = yaml.load(path.read_text())
        if data is None:
            data = CommentedMap()
        if not isinstance(data, CommentedMap):
            raise Refused([f"{dir_name}/{layout.PHASE_YML} must be a mapping of fields"])

        def put(key: str, values: list[str], *, flow: bool) -> None:
            # An empty list is no key at all: `tools: []` says nothing `tools` absent does not.
            if not values:
                data.pop(key, None)
                return
            sequence = CommentedSeq(values)
            old = data.get(key)
            # Keep how the author wrote it: `[query]` stays on one line, a block stays a block.
            if old.fa.flow_style() if isinstance(old, CommentedSeq) else flow:
                sequence.fa.set_flow_style()
            else:
                sequence.fa.set_block_style()
            data[key] = sequence

        if change.kind is not None:
            data["kind"] = change.kind
            if change.kind == "script":
                # A script Phase runs no model, so nothing a model would use survives the switch.
                for key in ("tools", "queries", "scripts"):
                    data.pop(key, None)
                if not (change.script or data.get("script")):
                    raise Refused(["a script phase needs the .py file it runs — give its name"])
            else:
                data.pop("script", None)
        if change.script is not None:
            data["script"] = change.script
        if change.review is not None:
            data["review"] = change.review
        if change.tools is not None:
            put("tools", list(dict.fromkeys(change.tools)), flow=True)

        if change.outputs is not None:
            outputs = list(dict.fromkeys(name.strip() for name in change.outputs if name.strip()))
            bad = [name for name in outputs if "/" in name or name.startswith(".")]
            if bad:
                raise Refused(
                    [f"{', '.join(bad)}: an output is a file name in output/, not a path"]
                )
            removed = [name for name in data.get("outputs") or [] if name not in outputs]
            reading = {
                name: [
                    phase.dir_name
                    for phase in parsed.values()
                    if any(
                        declared.kind == "working"
                        and declared.path == f"{dir_name}/{layout.OUTPUT}/{name}"
                        for declared in phase.spec.inputs
                    )
                ]
                for name in removed
            }
            still = [f"{name} is read by {', '.join(by)}" for name, by in reading.items() if by]
            if still:
                raise Refused([f"{line} — disconnect it there first" for line in still])
            put("outputs", outputs, flow=False)
            # An output that is gone cannot be allowed to be empty.
            if change.may_be_empty is None and data.get("may_be_empty"):
                put("may_be_empty", [n for n in data["may_be_empty"] if n in outputs], flow=False)
        if change.may_be_empty is not None:
            put("may_be_empty", list(dict.fromkeys(change.may_be_empty)), flow=False)

        inputs = data.get("inputs")
        if not isinstance(inputs, CommentedSeq):
            inputs = CommentedSeq(inputs or [])
        held = [contract.Input.model_validate(dict(item)) for item in inputs]
        for gone in change.disconnect:
            for at in reversed(range(len(held))):
                if held[at] == gone:
                    del inputs[at]
                    del held[at]
        for wanted in change.connect:
            if wanted in held:
                continue
            if wanted.kind == "working":
                problem = contract.may_read(number, wanted.path)
                head, _, rest = wanted.path.partition("/")
                if not problem and head != layout.BRIEF_MD:
                    source = parsed.get(head)
                    name = rest.removeprefix(f"{layout.OUTPUT}/")
                    if source is None:
                        problem = f"{head}'s phase.yml does not parse, so its outputs are unknown"
                    elif (
                        not rest.startswith(f"{layout.OUTPUT}/") or name not in source.spec.outputs
                    ):
                        problem = (
                            f"{wanted.path} is not one of {head}'s outputs — only a declared "
                            f"output in {layout.OUTPUT}/ reaches a later phase"
                        )
                if problem:
                    raise Refused([problem])
            else:
                resolved = layout.resolve_input(directory, directory, "reference", wanted.path)
                if resolved is None or not resolved.is_file():
                    raise Refused([f"reference {wanted.path} is not a file in this agent"])
            inputs.append(CommentedMap({wanted.kind: wanted.path}))
            held.append(wanted)
        if inputs:
            data["inputs"] = inputs
        else:
            data.pop("inputs", None)

        buffer = StringIO()
        yaml.dump(data, buffer)
        text = buffer.getvalue()
        contract.PhaseSpec.model_validate(YAML(typ="safe").load(text) or {})
        return text
    except YAMLError as exc:
        raise Refused(
            [f"{dir_name}/{layout.PHASE_YML} does not parse — fix it in the file: {exc}"]
        ) from None
    except ValidationError as exc:
        # The changed file, refused in the words `contract.load` would have used. Also what a
        # malformed input already in the file is refused with.
        raise Refused(contract.said(exc)) from None
