"""Connecting a file to a Phase — the canvas's drawn connector — and choosing the ref an Agent
runs on, with the comments in `phase.yml` and `agent.yml` kept.

A person who wrote a comment in `phase.yml` meant it to stay, so the file is edited round-trip
with `ruamel.yaml` rather than parsed and dumped: the new input is appended and every other line,
comment and quote stays as it was written.

**A refused connection writes nothing.** It is checked against `contract.may_read`, the ordering
rule `load` enforces, and must name a file the earlier Phase declares, since only `output/` is
handed to the next Phase; the new text is then checked against `PhaseSpec`, the model
`contract.load` reads it with. Everything else about a Phase changes in the agent chat.
"""

from io import StringIO
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError

from . import contract, layout


def pin_ref(directory: Path, ref: str) -> None:
    """Write `ref:` into `agent.yml`, every other line as it was. What choosing another ref for an
    Agent whose ref was deleted does, and what startup does for one written before every Agent
    named its ref. A file that does not parse as a mapping is left alone for its author."""
    path = directory / layout.AGENT_YML
    yaml = YAML()
    yaml.preserve_quotes = True
    # No re-wrapping: a long description stays the one line its author wrote.
    yaml.width = 1_000_000
    try:
        data = yaml.load(path.read_text())
    except (OSError, YAMLError):
        return
    if not isinstance(data, CommentedMap):
        return
    data["ref"] = ref
    buffer = StringIO()
    yaml.dump(data, buffer)
    path.write_text(buffer.getvalue())


def unpinned(directory: Path) -> bool:
    """An `agent.yml` that parses and names no ref: one written while blank meant the default."""
    try:
        data = YAML(typ="safe").load((directory / layout.AGENT_YML).read_text())
    except (OSError, YAMLError):
        return False
    return isinstance(data, dict) and not data.get("ref")


def moved_ref(directory: Path, text: str) -> tuple[str, str] | None:
    """`(from, to)` when `text`, written as this Agent's `agent.yml`, names another ref than the
    one it is on, or None. The one rule both writers of `agent.yml` ask — the agent chat and the
    file editor — so an Agent leaves its ref only once that ref was deleted, the same as choosing
    another on its page. A file that does not parse, before or after, is `contract.load`'s to
    refuse, not this."""
    safe = YAML(typ="safe")
    try:
        before = safe.load((directory / layout.AGENT_YML).read_text())
        after = safe.load(text)
    except (OSError, YAMLError):
        return None
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    was, now = str(before.get("ref") or ""), str(after.get("ref") or "")
    return (was, now) if was and now != was else None


def ref_refusal(moved: tuple[str, str]) -> str:
    """Why a write moving an Agent off its ref was refused, in one wording for both writers."""
    was, now = moved
    return (
        f"agent.yml names the ref `{was}`, and an Agent stays on the ref it was made on; "
        f"`{now or 'no ref'}` was not written. Choose another ref on the agent's page only "
        f"once `{was}` is deleted."
    )


class Change(BaseModel):
    """Inputs to add, at the end. One already there changes nothing, so a retry is harmless."""

    model_config = ConfigDict(extra="forbid")

    connect: list[contract.Input] = []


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
    if not change.connect:
        raise Refused(["nothing to connect"])

    # The other Phases as they parse now: what an earlier Phase declares.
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

        inputs = data.get("inputs")
        if not isinstance(inputs, CommentedSeq):
            inputs = CommentedSeq(inputs or [])
        held = [contract.Input.model_validate(dict(item)) for item in inputs]
        before = len(held)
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
        if len(held) == before:
            # Every input asked for is already there: the file as it is, not a re-dump of it.
            return path.read_text()
        data["inputs"] = inputs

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
