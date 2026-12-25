import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessageChunk

from ..core import preferences, transcript
from ..core.deployment import MAIN
from ..core.events import Event
from ..core.llm import answered_by, failure, provider_of, reasoning_of, text_of
from ..modelstore import grounding
from ..modelstore.client import Bound, open_store
from .build import (
    COMPACTION_TAG,
    build_agent,
    build_editor_agent,
)
from .session import Session, matched_pairs, replay
from .tools.dashboards import DashboardContext
from .tools.editor import EditContext

Build = Callable[[str], Awaitable[Any]]

Sink = Callable[[str, Event], Awaitable[None]]


def sink(chat_id: str) -> Sink:
    """The transcript as a sink — what both chats pass, and the default everywhere but an Agent."""

    async def append(turn_id: str, event: Event) -> None:
        await transcript.append(chat_id, turn_id, event)

    return append


async def run_turn(
    build: Build,
    append: Sink,
    thread: str,
    question: str,
    cancel: asyncio.Event | None = None,
    files: list[str] | None = None,
) -> AsyncIterator[Event]:
    turn_id = uuid.uuid4().hex
    buffer = {"thinking": "", "text": ""}

    async def flush() -> None:
        # Reasoning precedes answer text within a model call, so draining in this order keeps
        # the stored order faithful to the live one.
        for kind in ("thinking", "text"):
            if buffer[kind]:
                block = Event(type=kind, data={"text": buffer[kind]})
                buffer[kind] = ""
                await append(turn_id, block)

    try:
        user_event = Event(type="user", data={"text": question, "files": files or []})
        await append(turn_id, user_event)
        yield user_event

        agent = await build(turn_id)
        config = {"configurable": {"thread_id": thread}}
        # A thread holds one provider's own blocks and another provider refuses them, so a chat
        # begun on one model is not continued on another. A Phase has no checkpointer and so no
        # history to check.
        if getattr(agent, "checkpointer", None):
            history = (await agent.aget_state(config)).values.get("messages", [])
            before, now = answered_by(history), provider_of()
            if before and before != now:
                if preferences.current().on_provider_change == "refuse":
                    raise RuntimeError(
                        f"This chat was answered by {before}, and the model is now {now}. "
                        "Start a new chat, or in Setup › Assistant choose to start a new thread "
                        "when the provider changes, which continues this one without its "
                        "earlier turns."
                    )
                # Named by provider, so switching back finds the original thread again.
                config = {"configurable": {"thread_id": f"{thread}@{now}"}}
        async for mode, payload in agent.astream(
            {"messages": [{"role": "user", "content": question}]},
            config=config,
            stream_mode=["custom", "messages"],
        ):
            if mode == "custom":
                # Flush first: the thinking that led to a tool call belongs above it.
                await flush()
                event = Event(**payload)
                # The two wire-only types: `tool_end` carries the whole of a script's output
                # trimmed, and the workspace holds the script an approval asks about, so
                # neither is state that would exist nowhere else.
                if event.type not in ("output", "approval"):
                    await append(turn_id, event)
                yield event
            else:
                chunk, meta = payload
                # Two things must not reach the transcript as the agent's answer: tool return
                # values (run_query's is a JSON row dump) and the summarizer's output.
                tagged = COMPACTION_TAG in (meta.get("tags") or [])
                if isinstance(chunk, AIMessageChunk) and not tagged:
                    if thinking := reasoning_of(chunk):
                        buffer["thinking"] += thinking
                        yield Event(type="thinking", data={"delta": thinking})
                    if text := text_of(chunk):
                        buffer["text"] += text
                        yield Event(type="text", data={"delta": text})

            # After the event and not before it: a stopped script emits its own `tool_end`, and
            # breaking first dropped it — the turn replayed as a step that never finished.
            if cancel and cancel.is_set():
                break

        await flush()
    except Exception as exc:  # noqa: BLE001 — a failed turn is a transcript entry, not a 500
        await flush()
        event = Event(type="error", data={"message": failure(exc)})
        await append(turn_id, event)
        yield event

    yield Event(type="done", data={"turn_id": turn_id})


async def stream_turn(
    chat_id: str,
    question: str,
    saver,
    cube: Bound,
    cancel: asyncio.Event | None = None,
    files: list[str] | None = None,
    approvals: asyncio.Queue | None = None,
    ask_scripts: bool = True,
) -> AsyncIterator[Event]:
    # `cube` is the app's session: borrowed, never closed here.

    async def build(turn_id: str):
        chat = await transcript.get(chat_id)
        session = Session(
            catalog=await cube.catalog(),
            # Bound by the caller to the chat's own ref, once for the whole turn.
            client=cube,
            max_rows=preferences.current().max_rows,
            chat_id=chat_id,
            turn_id=turn_id,
            cancel=cancel,
            approvals=approvals,
            ask_scripts=ask_scripts,
        )
        # Seeded from the log, so "show me the SQL for that" still answers on turn three.
        logged = await transcript.events(chat_id)
        session.executed, session.rejected = replay(logged)
        session.matched = matched_pairs(logged)
        session.grounding = await grounding.load(cube.store, cube.ref)

        return await build_agent(
            session,
            checkpointer=saver,
            dashboards=DashboardContext(
                catalog=session.catalog,
                ref=chat.ref if chat else "",
                executed=session.executed,
            ),
        )

    async for event in run_turn(build, sink(chat_id), chat_id, question, cancel, files):
        yield event


async def stream_edit_turn(
    chat_id: str,
    question: str,
    saver,
    cancel: asyncio.Event | None = None,
    *,
    prepared: list[dict] | None = None,
) -> AsyncIterator[Event]:
    """One editor turn. `prepared` is every Agent's prepared queries, handed in because Agents
    sit a tier above this one, so `validate_model` can say which it breaks.

    Nothing about the model is passed in: the agent reads the ref's draft, which is where every
    unpublished edit lives. `EditContext.staged` carries only this turn's own proposals, which
    are on no ref and in no file until the user accepts them.
    """
    # The ref is the chat's own, fixed when it was created: an edit chat is a conversation about
    # one ref, and a transcript that followed a page's selection would describe edits to a model
    # it was not editing.
    chat = await transcript.get(chat_id)
    ref = (chat and chat.ref) or MAIN
    # The store and nothing else: the one tool that needs Cube is `validate_model`, and it goes
    # through `workspace.validate`, which compiles on the throwaway ref it compiles — a session
    # pinned to this ref would be the wrong one.
    async with await open_store() as model_store:

        async def build(_turn_id: str):
            return build_editor_agent(
                EditContext(store=model_store, ref=ref, prepared=prepared or []),
                ref,
                checkpointer=saver,
            )

        async for event in run_turn(build, sink(chat_id), chat_id, question, cancel):
            yield event
