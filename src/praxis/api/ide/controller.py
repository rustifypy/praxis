"""What every editor route needs before it can answer.

`STATUS` is the one place a workspace refusal becomes a status code. The kinds are
`modelstore.editing.workspace`'s; the codes are HTTP's, and keeping the mapping here is what stops
two routes disagreeing about what a rejected edit is.
"""

from contextlib import asynccontextmanager

from fastapi import HTTPException

from ...agents import runner
from ...core import boards, transcript
from ...core import refs as ref_rows
from ...modelstore import StoreError
from ...modelstore.client import ModelStore, RefBusy, hidden, open_store

STATUS = {
    "ref": 404,
    "path": 400,
    "missing": 404,
    "rejected": 400,
    "store": 502,
    # The ref moved under a dirty draft, or between reading and writing it.
    "stale": 409,
    "changed": 409,
}


def named(ref: str) -> str:
    """The ref, or 404 when it is one of praxis's throwaways. They are never named by a person,
    so they answer as if absent; `GET /refs/{ref}/rejected` is the one route that reads one."""
    if not ref or hidden(ref):
        raise HTTPException(404, f"no ref named {ref!r}")
    return ref


@asynccontextmanager
async def store():
    """The store, with its refusals as status codes: a held lock is 409, anything else the store
    says is a 502 -- the request was fine, the service behind it was not."""
    try:
        async with await open_store() as opened:
            yield opened
    except RefBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except StoreError as exc:
        raise HTTPException(404 if exc.missing else 502, str(exc)) from None


async def resolved(opened: ModelStore, ref: str) -> str:
    """A consumer's ref name as a store ref: `''` is the default. A ref the store does not have
    is 410 -- something named it, so it existed once."""
    try:
        return await opened.resolve(ref)
    except StoreError as exc:
        if exc.missing:
            raise HTTPException(410, str(exc)) from None
        raise


async def saved_queries() -> list[dict]:
    """Everything stored that follows the default ref: tiles on boards bound to `''`, and
    Agents' prepared queries, which a Run sends to the default ref. What moving the default
    is checked against."""
    return [*await boards.saved_queries([""]), *runner.prepared_queries([""])]


async def saved_for(opened: ModelStore, ref: str) -> list[dict]:
    """The saved queries bound to this ref, for a save's impact: boards and Agents naming it, and
    when it is the default, everything that follows the default too."""
    bound = [ref, ""] if ref == await opened.resolve("") else [ref]
    return [*await boards.saved_queries(bound), *runner.prepared_queries(bound)]


async def uses(ref: str, *, is_default: bool) -> dict:
    """What is bound to a ref, for the delete sheet and the list: question chats and boards by
    name, and the default's `''` ones too; and the Agents naming it."""
    return {
        "chats": await ref_rows.chats_on(ref, is_default=is_default),
        "boards": await ref_rows.boards_on(ref, is_default=is_default),
        # By name only: an Agent that follows the default keeps following it.
        "agents": runner.naming(ref),
        "editor_chats": len(await transcript.editor_chats(ref)),
    }
