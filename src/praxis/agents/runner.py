"""One Run: the loop that executes Phases, pauses at **Gates**, and fails loudly.

`advance` is the only entry point a route needs, and calling it repeatedly is how a Run proceeds.
It runs Phases until one of four things happens: a Gate is reached, a Phase fails, the Run ends,
or the caller cancels. It is not "run one Phase" — a Phase with `review: none` was written to be
run *through*, and stopping after it anyway would make the Gate a suggestion.

**Everything that goes wrong fails the Phase.** A spent model-call limit, an unanswered approval,
a declared output that never appeared: each stops the Run where it is and says why. This is not
defensiveness, it is the whole difference between an unattended Run and a chat. A chat that runs
out of model calls writes the best answer it has and a person reads it in context. A Run that did
the same would leave a confident file in `output/` that the next Phase would treat as finished
work — so `exit_behavior` here is `error`, not `end`.

The Phase list comes from `run.json`, fixed when the Run began, and not from the folders as they
are now. An Agent edited mid-Run must not change what this Run is.
"""

import asyncio
import contextlib
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware

from ..core.config import settings
from ..core.events import Event
from ..core.filelock import try_lock
from ..core.llm import build_model
from ..llm_turn.middleware import AuditLog
from ..llm_turn.prompts import grounding_section, keys_in, warehouses_section
from ..llm_turn.session import Session
from ..llm_turn.turn import Sink, run_turn
from ..modelstore import grounding
from ..modelstore.client import open_store
from ..sandbox import SandboxError, open_sandbox
from ..sandbox import profile as profiles
from . import contract, events, layout, prompt, state, tools

# Tighter than a chat's 40, and it raises rather than ending. A Phase is a scoped task: needing
# twenty model calls to write one document is a sign the Phase is doing two Phases' work.
PHASE_MODEL_CALLS = 20
PHASE_PYTHON_CALLS = 8

# What counts as data rather than prose, and so arrives as a shape instead of contents. By
# extension and not by sniffing: crude, but a wrong guess here costs a re-run, while sniffing
# wrongly on a 200MB file costs the Phase.
TABULAR = (".csv", ".tsv", ".parquet", ".xlsx", ".xls", ".json", ".jsonl")


class Busy(RuntimeError):
    """Another Run of this Agent holds the lock."""


@contextlib.contextmanager
def hold(agent: Path):
    """One Run at a time per Agent.

    Deliberately not `core.jobs.hold`, whose lock is machine-wide: a twelve-minute Run must not
    block a model rebuild, and a model rebuild must not block every Agent. Different Agents run
    concurrently — they share nothing but this process.
    """
    agent.mkdir(parents=True, exist_ok=True)
    handle = (agent / layout.LOCK).open("a+")
    try:
        try:
            try_lock(handle)
        except OSError:
            handle.seek(0)
            raise Busy(handle.read().strip() or "another run") from None
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid {os.getpid()}")
        handle.flush()
        yield
    finally:
        handle.close()


def root() -> Path:
    return settings.agents_path


def agents() -> list[str]:
    """Every Agent folder, by name. A folder without an `agent.yml` is not one — the root is a
    directory someone else also keeps things in."""
    here = root()
    if not here.is_dir():
        return []
    found = [p.name for p in here.iterdir() if (p / layout.AGENT_YML).is_file()]
    return sorted(found)


def naming(ref: str) -> list[str]:
    """The Agents whose `agent.yml` names this ref, for what deleting it would leave behind: they
    are listed and never edited, and `validate_agent` refuses each until it names another."""
    return [
        name
        for name in agents()
        if (agent := contract.load(layout.agent_dir(root(), name))[0]) and agent.spec.ref == ref
    ]


def prepared_queries(refs: list[str] | None = None) -> list[dict]:
    """Every Agent's prepared queries, in the shape `modelstore.editing.impact` reads, so a model
    change can say which Agent it breaks the way it says which tile. The one listing of them.

    Read off the folders each time: an Agent is files, and a query edited a moment ago is the one
    a Run will send. An Agent that does not load lists what parses; a query that is not JSON is
    the contract's refusal to make, not this one's. With `refs`, only Agents whose `agent.yml`
    names one of them; each entry carries its `ref`.
    """
    found = []
    for name in agents():
        agent, _ = contract.load(layout.agent_dir(root(), name))
        if agent is None or (refs is not None and agent.spec.ref not in refs):
            continue
        for phase in agent.phases:
            for query in phase.spec.queries:
                try:
                    body = json.loads((phase.directory / layout.QUERIES / query).read_text())
                except (OSError, ValueError):
                    continue
                found.append(
                    {
                        "kind": "prepared query",
                        "where": f"{name} / {phase.dir_name}",
                        "title": query.removesuffix(".json"),
                        "query": body,
                        "ref": agent.spec.ref,
                    }
                )
    return found


def begin(agent_name: str, brief: str) -> tuple[state.RunState | None, contract.Report]:
    """Create a Run: its folder, its **Brief**, and `run.json` at Phase one.

    The Agent is validated first and a broken one never gets a Run folder. A half-created Run that
    exists only to say the Agent was wrong would be one more thing in the Runs list to explain.
    """
    directory = layout.agent_dir(root(), agent_name)
    agent, report = contract.load(directory)
    if agent is None or not report.ok:
        return None, report

    run_id = f"{time.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
    run = layout.run_dir(directory, run_id)
    run.mkdir(parents=True)
    # The Brief is a Working input like any other, so it is a file in the Run before anything
    # runs — and a permanent record of what this Run was actually asked for.
    (run / layout.BRIEF_MD).write_text(brief)
    fresh = state.begin(
        run_id, agent_name, [phase.dir_name for phase in agent.phases], agent.spec.ref
    )
    state.write(run, fresh)
    _point_at_latest(directory, run_id)
    return fresh, report


def _point_at_latest(directory: Path, run_id: str) -> None:
    # A convenience for whoever is in a terminal, and nothing reads it: `runs/latest` is a
    # symlink, so a filesystem that will not make one costs a shortcut and not a Run.
    link = layout.runs_dir(directory) / layout.LATEST
    with contextlib.suppress(OSError, NotImplementedError):
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(run_id)


async def advance(
    agent_name: str,
    run_id: str,
    cancel: asyncio.Event | None = None,
    approvals: asyncio.Queue | None = None,
) -> AsyncIterator[Event]:
    """Run Phases until a Gate, a failure, or the end of the Agent.

    Holds the Agent's lock throughout, so a second caller gets `Busy` rather than two Runs writing
    one `runs/latest`. Every event is both yielded and appended to the Run's log: the log is what
    someone watching a Run reads, and the yield is what the stream they are watching carries.
    """
    directory = layout.agent_dir(root(), agent_name)
    run = layout.run_dir(directory, run_id)
    with hold(directory):
        agent, report = contract.load(directory)
        current = state.read(run)
        if agent is None or current is None:
            yield Event(type="error", data={"message": "; ".join(report.errors) or "no such run"})
            return
        # Re-checked here and not only at authoring time: the folder may have been edited by hand
        # since, and a Run is the expensive place to discover it.
        if not report.ok:
            current.status, current.error = "failed", "; ".join(report.errors)
            state.write(run, current)
            yield Event(type="error", data={"message": current.error})
            return

        append = events.sink(run)
        while True:
            phase = next((p for p in agent.phases if p.dir_name == current.current), None)
            if phase is None:
                current.status, current.current, current.ended_at = "done", "", time.time()
                state.write(run, current)
                yield Event(type="done", data={"run_id": run_id, "status": "done"})
                return

            async for event in _one_phase(agent, phase, run, current, append, cancel, approvals):
                yield event

            record = current.phase(phase.dir_name)
            if record is None or record.status == "failed":
                current.status, current.ended_at = "failed", time.time()
                current.error = (record and record.error) or "the phase failed"
                state.write(run, current)
                yield Event(type="done", data={"run_id": run_id, "status": "failed"})
                return

            following = _after(agent, phase.dir_name)
            current.current = following
            if phase.spec.review == "required" and following:
                current.status, current.waiting = "paused", "gate"
                state.write(run, current)
                yield Event(
                    type="done", data={"run_id": run_id, "status": "paused", "gate": following}
                )
                return
            current.status, current.waiting = "running", ""
            state.write(run, current)
            if cancel is not None and cancel.is_set():
                yield Event(type="done", data={"run_id": run_id, "status": "paused"})
                return


def _after(agent: contract.Agent, dir_name: str) -> str:
    names = [p.dir_name for p in agent.phases]
    following = names.index(dir_name) + 1
    return names[following] if following < len(names) else ""


async def _one_phase(
    agent: contract.Agent,
    phase: contract.Phase,
    run: Path,
    current: state.RunState,
    append: Sink,
    cancel: asyncio.Event | None,
    approvals: asyncio.Queue | None,
) -> AsyncIterator[Event]:
    """Execute one Phase and record what it did. Never raises: a Phase's failure is its status."""
    record = current.phase(phase.dir_name)
    if record is None:
        return
    record.status, record.started_at, record.error = "running", time.time(), ""
    # The Run is running while one of its Phases is, and not otherwise. Set here, where a Phase
    # starts, so a Run resumed from a Gate or a re-run says so the moment it does.
    current.status, current.waiting, current.error, current.ended_at = "running", "", "", 0.0
    state.write(run, current)

    output = layout.phase_output(run, phase.dir_name)
    scratch = layout.phase_scratch(run, phase.dir_name)
    output.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    # One workspace per Run, so a later Phase finds an earlier one's CSV beside its script. It is
    # not shared with any chat, and it is forgotten when the Run ends unless the Run failed.
    workspace = f"agent-{current.agent}-{current.id}"
    # The sandbox paths `extract` uploaded. Their bytes are already in `output/` or `scratch/`, so
    # `_collect` copying them back would move a large file twice for nothing.
    pushed: set[str] = set()

    try:
        material, missing = await _gather(agent, phase, run, workspace)
        if missing:
            raise RunFailed(f"input missing: {', '.join(missing)}")

        # Snapshotted after the inputs are pushed and before anything runs, so what comes back
        # is what *this* Phase wrote. One workspace per Run means an earlier Phase's files are
        # still sitting there, and without this they would be re-collected into every later
        # Phase's `scratch/`.
        already = await _listing(workspace)

        async for event in _model_phase(
            agent,
            phase,
            output,
            scratch,
            pushed,
            workspace,
            material,
            append,
            cancel,
            approvals,
            ref=current.ref,
        ):
            yield event
        # Stopped on purpose, so say that — and not "declared output not produced", which is
        # what the missing files would otherwise report.
        if cancel is not None and cancel.is_set():
            raise RunFailed("stopped by the user")

        landed = await _collect(workspace, phase, output, scratch, already | pushed)
        absent = [name for name in phase.spec.outputs if not (output / name).is_file()]
        if absent:
            raise RunFailed(f"declared output not produced: {', '.join(absent)}")
        # A delimited file with a header and nothing under it is present and empty, and the next
        # Phase reads it as "there is nothing" — an agent that cannot find its data writes just
        # the header, and without this the Phase passes. Only .csv/.tsv are
        # checked — a line count means nothing for parquet or xlsx — and `may_be_empty` names the
        # files for which no rows is a correct answer.
        headless = []
        for name in phase.spec.outputs:
            if not name.lower().endswith((".csv", ".tsv")) or name in phase.spec.may_be_empty:
                continue
            with (output / name).open(errors="replace") as handle:
                lines = (line for line in handle if line.strip())
                if next(lines, None) is None or next(lines, None) is None:
                    headless.append(name)
        if headless:
            raise RunFailed(f"declared output has no rows: {', '.join(headless)}")
        record.outputs = landed
        record.status = "done"
    except RunFailed as exc:
        record.status, record.error = "failed", str(exc)
        failure = Event(type="error", data={"message": str(exc), "phase": phase.dir_name})
        await append(phase.dir_name, failure)
        yield failure
    except (SandboxError, OSError) as exc:
        record.status, record.error = "failed", f"{type(exc).__name__}: {exc}"
        failure = Event(type="error", data={"message": record.error, "phase": phase.dir_name})
        await append(phase.dir_name, failure)
        yield failure
    except BaseException:
        # The stream went away mid-Phase: a closed tab or a dropped connection cancels this
        # generator from outside, and nothing above gets to write the outcome. Left alone,
        # `run.json` would say `running` for ever — a Run nobody is running, which the page shows
        # as still going. Re-raised: the cancellation is not ours to swallow.
        record.status, record.error = "failed", "the phase stopped before it finished"
        current.status, current.error = "failed", record.error
        current.ended_at = time.time()
        raise
    finally:
        record.ended_at = time.time()
        # Re-running a Phase invalidates what came after it: the output is still there and still
        # readable, and what is gone is the claim that it follows from this.
        state.mark_stale_after(current, phase.dir_name)
        state.write(run, current)


class RunFailed(RuntimeError):
    """A Phase's own refusal — an input that is not there, an output that never appeared."""


async def _gather(
    agent: contract.Agent, phase: contract.Phase, run: Path, workspace: str
) -> tuple[prompt.Material, list[str]]:
    """Read the Phase's declared inputs, and push the Working ones to the sandbox.

    Both happen here because they are one question asked twice: which files does this Phase
    depend on. Pushing on every Phase rather than once per Run is what makes the **Gate** work —
    a person who edited `output/summary.md` at the Gate has to be the one the next Phase reads.
    """
    material = prompt.Material()
    missing: list[str] = []
    pushing: list[Path] = []

    # Prepared work is part of the definition, so it is read from the Agent's folder like a
    # Reference — and like one, a file that is not there is a missing input, not a quiet skip.
    for name in phase.spec.queries:
        found = phase.directory / layout.QUERIES / name
        if found.is_file():
            material.queries.append((name, found.read_text()))
        else:
            missing.append(f"{layout.QUERIES}/{name}")
    for name in phase.spec.scripts:
        found = phase.directory / name
        if found.is_file():
            material.scripts.append((name, found.read_text()))
        else:
            missing.append(name)

    for declared in phase.spec.inputs:
        resolved = layout.resolve_input(agent.directory, run, declared.kind, declared.path)
        if resolved is None or not resolved.is_file():
            missing.append(declared.path)
            continue
        if declared.kind == "reference":
            text = resolved.read_text(errors="replace")
            material.references.append(
                (declared.path, prompt.clip(text, declared.path, material.truncated))
            )
            continue
        # A Working input goes to the sandbox whatever it is, so `run_python` can reach it; what
        # differs is whether the model sees its words or only its shape.
        pushing.append(resolved)
        if resolved.suffix.lower() in TABULAR:
            continue
        text = resolved.read_text(errors="replace")
        material.working_text.append(
            (declared.path, prompt.clip(text, declared.path, material.truncated))
        )

    if missing or not pushing:
        return material, missing

    async with await open_sandbox() as sandbox:
        # Deleted before it is pushed, and this is the line the **Gate** depends on. The sandbox
        # renames on collision — a second upload of `revenue.csv` lands as `revenue-2.csv` — and
        # one workspace per Run means the file is already there from the Phase that made it. So
        # without this, a person's edit at the Gate uploads to a *new* path and the next Phase's
        # script, asking for the name it was told, reads the version from before the edit.
        found, _ = await sandbox.listing(workspace)
        existing = {path.rsplit("/", 1)[-1]: path for path in found}
        landed: set[str] = set()
        for resolved in pushing:
            if resolved.name in existing:
                with contextlib.suppress(SandboxError):
                    await sandbox.delete(workspace, existing[resolved.name])
            # Streamed from disk: a Working input can be a large extract from an earlier Phase.
            with resolved.open("rb") as handle:
                pushed = await sandbox.upload(workspace, resolved.name, handle)
            landed.add(str(pushed.get("path") or resolved.name))

        # Only this Phase's own inputs. `profiles.saved` answers for the whole workspace, which is
        # every earlier Phase's files too — and a Phase seeing the shape of a file it never
        # declared is the scoping this design claims to do quietly not happening.
        for raw in await sandbox.profiles(workspace):
            shape = profiles.Profile.model_validate(raw)
            if shape.path in landed:
                material.working_shapes.append(shape.as_prompt())
    return material, missing


async def _model_phase(
    agent: contract.Agent,
    phase: contract.Phase,
    output: Path,
    scratch: Path,
    pushed: set[str],
    workspace: str,
    material: prompt.Material,
    append: Sink,
    cancel: asyncio.Event | None,
    approvals: asyncio.Queue | None,
    ref: str = "",
) -> AsyncIterator[Event]:
    """One `run_turn`, with a prompt assembled from the folder and the Bundles the Phase asked for.

    The store session is opened per Phase and pinned to the Run's ref, resolved once per Phase.
    A Run is not a request and may sit at a Gate for an hour, so borrowing the app's session
    would mean holding it open across that.
    """
    async with await open_store() as store:
        bound = store.at(await store.resolve(ref))
        session = Session(
            catalog=await bound.catalog(),
            client=bound,
            # No `max_rows`: a Phase has no `run_query`, and `extract` pages past any cap.
            # No `chat_id`: a Run writes no `results` row and has no transcript. The workspace is
            # its own, which is the distinction `Session.workspace_key` exists to make.
            workspace=workspace,
            cancel=cancel,
            approvals=approvals,
        )
        session.grounding = await grounding.load(store, bound.ref)
        instructions = (
            prompt.build(agent, phase, material)
            + await warehouses_section(keys_in(session.catalog), "phase")
            + grounding_section(session.grounding)
        )

        async def build(_turn_id: str):
            model = build_model()
            return create_agent(
                model=model,
                tools=tools.build_phase_tools(session, phase, output, scratch, pushed, material),
                system_prompt=instructions,
                middleware=[
                    AuditLog(),
                    # `error` and not `end`: a Phase that ran out of model calls must fail rather
                    # than write its best guess into `output/` for the next Phase to build on.
                    ModelCallLimitMiddleware(run_limit=PHASE_MODEL_CALLS, exit_behavior="error"),
                    ToolCallLimitMiddleware(
                        tool_name="run_python",
                        run_limit=PHASE_PYTHON_CALLS,
                        exit_behavior="error",
                    ),
                ],
            )

        # The Phase's own thread, so a Phase is a scoped task rather than a conversation that
        # remembers the last Run of the same Agent.
        thread = f"{workspace}:{phase.dir_name}"

        # Filed under the Phase's name rather than the turn's random id, so the Run's log reads
        # as one section per Phase — which is how the Run page tells the story. A Phase's
        # failure is filed the same way.
        async def in_this_phase(_turn_id: str, event: Event) -> None:
            await append(phase.dir_name, event)

        failed = ""
        async for event in run_turn(build, in_this_phase, thread, "Begin this Phase.", cancel):
            if event.type == "error":
                failed = event.data.get("message") or "the phase's model ended in an error"
            yield event
        if failed:
            # The model's own words, so the Phase and the Run say what went wrong, not that
            # something did.
            raise RunFailed(failed)


async def _listing(workspace: str) -> set[str]:
    """What is in the Run's workspace now. An absent sandbox is an empty set: a prose Phase never
    opens one, and a Phase must not fail for not having used a service it did not need."""
    try:
        async with await open_sandbox() as sandbox:
            found, _ = await sandbox.listing(workspace)
    except SandboxError:
        return set()
    return set(found)


async def _collect(
    workspace: str,
    phase: contract.Phase,
    output: Path,
    scratch: Path,
    skip: set[str],
) -> list[str]:
    """Bring the sandbox's files back: declared outputs to `output/`, everything else to
    `scratch/`.

    Only `output/` is visible to the next Phase, which is what keeps the declaration meaningful.
    `scratch/` exists because a chart nobody thought to declare is still worth keeping, and
    discarding it silently would be the first surprise of every new Agent.

    `skip` is what is not this Phase's script output: files there before the Phase began, and the
    files `extract` uploaded, whose bytes the portal already holds. So a script that rewrites an
    extract under the same name is not collected — it should write a new name, which says what
    it did.

    **A file that came back from the sandbox wins over one `write_output` wrote.** An agent can
    make `revenue.csv` with a tool and then write the same name with `write_output`, having
    retyped the rows out of a query's reply. One is data that went
    through Cube and one is data a model transcribed, and the transcription must not be the copy
    the next Phase reads.
    """
    landed = [name for name in phase.spec.outputs if (output / name).is_file()]
    try:
        async with await open_sandbox() as sandbox:
            found, _ = await sandbox.listing(workspace)
            for path in sorted(set(found) - skip):
                name = path.rsplit("/", 1)[-1]
                target = output / name if name in phase.spec.outputs else scratch / name
                data, _ = await sandbox.read(workspace, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                if name in phase.spec.outputs and name not in landed:
                    landed.append(name)
    except SandboxError:
        # A Phase that never touched the sandbox is the common case for a prose Phase, and an
        # absent sandbox must not fail one. A missing declared output is caught by the caller.
        return landed
    return landed


async def forget(agent_name: str, run_id: str) -> None:
    """Drop the Run's sandbox workspace. Called when a Run ends well.

    Not on failure: the workspace is where a failed Phase's half-written files are, and that is
    the one time somebody wants to look. Portal disk keeps every Run either way — the sandbox's
    volume is not ours and cannot be browsed from the Runs page.
    """
    with contextlib.suppress(SandboxError):
        async with await open_sandbox() as sandbox:
            await sandbox.forget(f"agent-{agent_name}-{run_id}")
