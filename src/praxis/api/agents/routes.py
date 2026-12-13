"""HTTP for Agents: the definition, the Runs, and the chat that authors both.

**Two routers, and the order they are registered in matters.** `/{agent}` is as broad as a path
parameter gets, so it would answer for `/chats` — the same collision that made `onboarding` run a
second router for `POST /pipeline/{stage}`. `chats` is registered first in `server.py`, and this is
the note saying why a reader must not reorder them.

A Run is not a request. `advance` streams while Phases execute and returns when it reaches a
**Gate**, so the browser calls it again to go on; the Run's own state is in `run.json` throughout,
so a closed tab loses the stream and not the Run.
"""

import asyncio

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from ...agents import authoring, contract, layout, revise, runner, state, structure
from ...agents import chat as agent_chat
from ...core import refs, transcript
from ..support import state as app_state
from ..support.preview import FilePreview
from ..support.stream import turn_stream
from . import controller, dto

router = APIRouter(prefix="/api/agents")
# Its own router for the reason `onboarding.pipeline` has one: registered ahead of `router`, so an
# agent can never be named in a way that swallows the chat surface.
chats = APIRouter(prefix="/api/agents/chats")

# `chats` is a path segment under this prefix, so it cannot also be an agent's folder name.
RESERVED = frozenset({"chats"})


# --- the agent ----------------------------------------------------------------


@router.get("")
async def list_agents() -> list[dict]:
    return [agent_chat.summary(name) for name in runner.agents()]


@router.post("")
async def create_agent(body: dto.NewAgent) -> dict:
    if not layout.AGENT_NAME.match(body.name):
        raise HTTPException(400, "an agent name is lower case letters, digits and hyphens")
    if body.name in RESERVED:
        raise HTTPException(400, f"{body.name!r} is reserved")
    directory = layout.agent_dir(runner.root(), body.name)
    if directory.exists():
        raise HTTPException(409, f"{body.name} already exists")
    # Scaffolded through `authoring`, which is where what a new Agent *is* lives. The route had
    # its own copy for an hour and the two already disagreed about the opening line of CONTEXT.md.
    authoring.scaffold(
        runner.root(), body.name, body.title, await refs.pinned(body.ref), body.description
    )
    return agent_chat.summary(body.name)


@router.put("/{agent}/ref")
async def move_agent(agent: str, body: dto.AgentRef, request: Request) -> dict:
    """Choose another ref for an Agent whose ref was deleted, written into `agent.yml` with its
    comments kept. Refused while its ref still exists: what a Run reads is the Agent's own
    choice, made when it was made, and the agent chat is where its files change."""
    directory = controller.agent_or_404(agent)
    loaded, _ = contract.load(directory)
    if loaded is not None and not await app_state.gone(request.app, loaded.spec.ref):
        raise HTTPException(409, f"{agent} runs on {loaded.spec.ref!r}, which still exists")
    revise.pin_ref(directory, body.ref)
    return controller.agent_detail(agent)


@router.get("/{agent}")
async def read_agent(agent: str) -> dict:
    return controller.agent_detail(agent)


@router.get("/{agent}/files")
async def list_files(agent: str) -> list[str]:
    return controller.definition_files(controller.agent_or_404(agent))


@router.get("/{agent}/files/{path:path}", response_class=PlainTextResponse)
async def read_file(agent: str, path: str) -> str:
    directory = controller.agent_or_404(agent)
    if refusal := layout.writable(path):
        raise HTTPException(400, refusal)
    target = directory / path
    if not layout.contained(directory, target) or not target.is_file():
        raise HTTPException(404, f"{path} is not there")
    return target.read_text(errors="replace")


@router.put("/{agent}/files/{path:path}", response_model=dto.Written)
async def write_file(agent: str, path: str, body: dto.FileBody, request: Request) -> dict:
    directory = controller.agent_or_404(agent)
    # The rule the agent chat is refused by: an Agent leaves its ref only once that is deleted.
    moved = revise.moved_ref(directory, body.text) if path == layout.AGENT_YML else None
    if moved is not None and not await app_state.gone(request.app, moved[0]):
        raise HTTPException(409, revise.ref_refusal(moved))
    return controller.write_file(directory, path, body.text)


@router.patch("/{agent}/phases/{dir_name}", response_model=dto.Written)
async def revise_phase(agent: str, dir_name: str, body: revise.Change) -> dict:
    """Connect files to a phase — a connector drawn on the canvas — keeping the rest of its file."""
    return controller.revise_phase(controller.agent_or_404(agent), dir_name, body)


@router.post("/{agent}/structure/proposal", response_model=structure.Proposal)
async def propose_structure(agent: str, body: structure.Restructure) -> structure.Proposal:
    """What inserting or moving a phase would do — renames and rewrites — and why it would be
    refused. Changes nothing; it is what the canvas's confirm sheet shows."""
    return structure.propose(controller.agent_or_404(agent), body)


@router.post("/{agent}/structure", response_model=structure.Proposal)
async def restructure(agent: str, body: structure.Restructure) -> structure.Proposal:
    """Insert or move a phase, renumbering the folders and rewriting what names them."""
    return controller.restructure(controller.agent_or_404(agent), body)


# --- the runs ----------------------------------------------------------------


@router.get("/{agent}/runs")
async def list_runs(agent: str) -> list[dict]:
    return controller.run_summaries(controller.agent_or_404(agent))


@router.post("/{agent}/runs", response_model=dto.Started)
async def begin_run(agent: str, body: dto.NewRun) -> dict:
    controller.agent_or_404(agent)
    run, report = runner.begin(agent, body.brief)
    if run is None:
        # 422 and not 400: the body was fine and the *folder* is what will not run. The errors are
        # the same lines the authoring agent is given.
        raise HTTPException(422, "; ".join(report.errors) or "this agent cannot run")
    return {"run_id": run.id, "current": run.current}


@router.get("/{agent}/runs/{run_id}")
async def read_run(agent: str, run_id: str) -> dict:
    return controller.run_detail(controller.agent_or_404(agent), run_id)


@router.get("/{agent}/runs/{run_id}/events")
async def read_run_events(agent: str, run_id: str) -> list[dict]:
    return controller.run_events(controller.agent_or_404(agent), run_id)


@router.post("/{agent}/runs/{run_id}/advance")
async def advance_run(agent: str, run_id: str, request: Request):
    """Run Phases until the next **Gate**, streaming events as they happen.

    Keyed on `agent/run_id` in the same cancel registry a chat turn uses: the mechanism is
    identical — a closed tab must not leave a Phase burning model calls, nor a script waiting on
    an approval nobody is there to give.
    """
    directory = controller.agent_or_404(agent)
    _, current = controller.run_or_404(directory, run_id)
    if current.status in ("done", "failed"):
        raise HTTPException(409, f"this run is {current.status}")
    key = f"{agent}/{run_id}"
    approvals: asyncio.Queue = asyncio.Queue()
    request.app.state.approvals[key] = approvals

    def open_run(cancel: asyncio.Event):
        return runner.advance(agent, run_id, cancel, approvals)

    try:
        return turn_stream(request, key, open_run)
    except runner.Busy as exc:
        raise HTTPException(409, f"a run of {agent} is already going ({exc})") from exc


@router.post("/{agent}/runs/{run_id}/stop", response_model=dto.Stopped)
async def stop_run(agent: str, run_id: str, request: Request) -> dict:
    cancel = request.app.state.cancels.get(f"{agent}/{run_id}")
    if cancel is not None:
        cancel.set()
    return {"stopped": cancel is not None}


@router.post("/{agent}/runs/{run_id}/approve", response_model=dto.Decided)
async def approve_script(agent: str, run_id: str, body: dict, request: Request) -> dict:
    """Answer the approval a Phase's script is waiting on.

    The Run blocks until this arrives — the queue is in memory inside the Phase, so an answer that
    never comes costs that Phase and not the Run's record.
    """
    queue = request.app.state.approvals.get(f"{agent}/{run_id}")
    if queue is None:
        raise HTTPException(409, "nothing is waiting for approval on this run")
    await queue.put(str(body.get("choice", "no")))
    return {"decided": True}


@router.get("/{agent}/runs/{run_id}/artifacts/{path:path}", response_class=PlainTextResponse)
async def read_artifact(agent: str, run_id: str, path: str) -> str:
    directory = controller.agent_or_404(agent)
    run, current = controller.run_or_404(directory, run_id)
    return controller.artifact(run, current, path, writing=False).read_text(errors="replace")


@router.get("/{agent}/runs/{run_id}/preview/{path:path}", response_model=FilePreview)
async def preview_artifact(agent: str, run_id: str, path: str) -> FilePreview:
    """One output's head and row count — what the Run page shows under each Phase, so a person
    sees what landed without opening the file."""
    directory = controller.agent_or_404(agent)
    run, current = controller.run_or_404(directory, run_id)
    return controller.artifact_preview(run, current, path)


@router.put("/{agent}/runs/{run_id}/artifacts/{path:path}", response_model=dto.Written)
async def write_artifact(agent: str, run_id: str, path: str, body: dto.FileBody) -> dict:
    """Edit a Phase's output at its **Gate**. This is what the Gate is for.

    Whatever is here when the next Phase runs is what it reads: `_gather` pushes declared Working
    inputs to the sandbox on every Phase, so an edit made now is the version that arrives.
    """
    directory = controller.agent_or_404(agent)
    run, current = controller.run_or_404(directory, run_id)
    target = controller.artifact(run, current, path, writing=True)
    target.write_text(body.text)
    # Anything downstream that had already run no longer follows from this. Nothing has, at a
    # Gate — but a re-run reaches this same code, and then it has.
    state.mark_stale_after(current, path.split("/")[0])
    state.write(run, current)
    return {"path": path, "ok": True}


@router.post("/{agent}/runs/{run_id}/phases/{dir_name}/rerun", response_model=dto.Started)
async def rerun_phase(agent: str, run_id: str, dir_name: str) -> dict:
    """Point the Run back at one Phase so `advance` runs it again.

    The Phase is not run here — repositioning and executing are two things, and a caller that
    wanted both calls `advance` next. What this does record is that everything downstream is now
    **Stale**: its output is still on disk and still readable, and what is gone is the claim that
    it follows from what is above it.
    """
    directory = controller.agent_or_404(agent)
    run, current = controller.run_or_404(directory, run_id)
    record = current.phase(dir_name)
    if record is None:
        raise HTTPException(404, f"{dir_name} is not a phase of this run")
    state.mark_stale_after(current, dir_name)
    record.status, record.error = "pending", ""
    current.current, current.status, current.waiting, current.error = dir_name, "running", "", ""
    current.ended_at = 0.0
    state.write(run, current)
    return {"run_id": run_id, "current": dir_name}


@router.delete("/{agent}/runs/{run_id}", response_model=dto.Removed)
async def delete_run(agent: str, run_id: str, request: Request) -> dict:
    """Delete one Run. Nothing prunes automatically — an audit trail should go when someone says
    so, not to save disk.

    Refused while the Run is streaming: its Phase would go on writing into a folder that no
    longer exists, and the next `run.json` write would bring half of it back."""
    import shutil

    directory = controller.agent_or_404(agent)
    run, _ = controller.run_or_404(directory, run_id)
    if f"{agent}/{run_id}" in request.app.state.cancels:
        raise HTTPException(409, "this run is going — stop it before deleting it")
    await runner.forget(agent, run_id)
    shutil.rmtree(run, ignore_errors=True)
    return {"removed": True}


# --- the agent chat -----------------------------------------------------------


@chats.post("")
async def open_chat(body: dict, request: Request) -> dict:
    """A new chat for the Agent, replacing the one before it.

    The authoring chat keeps no history, like the model editor's: each conversation starts empty.
    It is still bound in `agents/<agent>/chat.json`, because that binding is how a turn finds which
    Agent it is writing. The chat it replaces is deleted with its checkpoints, unless a turn is
    still running on it, which another tab may be watching.
    """
    agent = str(body.get("agent", ""))
    if agent:
        controller.agent_or_404(agent)
    # On the Agent's ref, so whatever the chat makes is on it too; the default when its folder
    # does not load, the one case where it names none.
    loaded = contract.load(layout.agent_dir(runner.root(), agent))[0] if agent else None
    ref = loaded.spec.ref if loaded else await refs.default()
    made = await transcript.create(title=agent or "New agent", kind="agent", ref=ref)
    if agent:
        before = agent_chat.chat_of(agent)
        agent_chat.bind_chat(agent, made.id)
        if before and before not in request.app.state.cancels:
            await transcript.delete_chat(before)
            await transcript.forget_checkpoints(before)
    return {"chat_id": made.id, "agent": agent, "title": made.title}


@chats.post("/{chat_id}/messages")
async def send_message(chat_id: str, body: dto.Question, request: Request):
    found = await transcript.get(chat_id)
    if found is None or found.kind != "agent":
        raise HTTPException(404, "no such agent chat")
    return turn_stream(
        request,
        chat_id,
        lambda cancel: agent_chat.stream_agent_turn(
            chat_id, body.question, request.app.state.saver, cancel
        ),
    )


@chats.post("/{chat_id}/stop", response_model=dto.Stopped)
async def stop_chat_turn(chat_id: str, request: Request) -> dict:
    cancel = request.app.state.cancels.get(chat_id)
    if cancel is not None:
        cancel.set()
    return {"stopped": cancel is not None}
