"""The two events every tool authors: what it is doing, and how it ended.

One pair for all four toolsets. The dashboard and editor tools carried a byte-identical copy
of it each, and the query tools wrote `emit(Event(...))` out at every call site — three
spellings of one rule, which is how the shape a browser matches on drifts.

What a tool may put in `data` beyond `tool`/`label`/`ok` is per-toolset and asserted there by
`EVENT_KEYS`; this only decides the frame.

**`call` is what pairs an end with its start.** A model asks for several tools in one step and
they run concurrently, so ends arrive in any order and two calls of one tool are told apart by
nothing else. The id lives in a context variable rather than being passed around: each
concurrent call runs in its own task with its own copy of the context, so `end` finds the id its
own `start` set without any tool threading it through.
"""

import uuid
from contextvars import ContextVar

from ...core.events import Event, emit

_call: ContextVar[str] = ContextVar("tool_call", default="")


def start(tool: str, label: str, **data: object) -> str:
    call = uuid.uuid4().hex[:12]
    _call.set(call)
    emit(Event(type="tool_start", data={"tool": tool, "label": label, "call": call, **_kept(data)}))
    return call


def end(tool: str, ok: bool, **data: object) -> None:
    emit(
        Event(
            type="tool_end", data={"tool": tool, "ok": ok, **_kept({"call": _call.get(), **data})}
        )
    )


def _kept(data: dict) -> dict:
    # An absent note is no key rather than an empty one, so a caller can pass a conditional
    # without the event growing a field that says nothing. Compared against the empties rather
    # than tested for truth: `exit_code=0` and `ok=False` are answers.
    return {key: value for key, value in data.items() if value not in (None, "", [], {})}
