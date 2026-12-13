"""Refs as this machine labels them, and which one is the default.

**The store is the list; this table is only labels.** A ref exists when the model store has it,
and one with no row here is shown under its name. So a database deleted without the store's
volume loses labels, never refs.

Rows and the pointer only. Whether the store *has* a ref is a store question, so the one place a
consumer's ref becomes a store ref is `ModelStore.resolve`, a tier up: `core` cannot ask the
store.

**A chat, a board and an Agent each name one ref, chosen when it is made.** The default is
only what that choice starts on: it is copied into the consumer at creation (`pinned`), never
followed afterwards, so moving the default moves nothing already made. Deleting a ref moves
nothing either: what named it keeps naming it, and asks for another ref when next opened. MCP
connections and model builds may still name no ref, and `''` there means the default.
"""

import re
import time
from dataclasses import dataclass

import sqlalchemy as sa

from . import db
from . import deployment as connection
from .deployment import MAIN

# With throwaways, well inside Cube's 32-model compile cache. Past that the least used model
# recompiles on its next query, which costs seconds, never a failure.
MAX_REFS = 16

NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")

# Praxis makes refs with these prefixes for a moment and deletes them (`modelstore.client
# .THROWAWAY`). A person's ref may not start with one, so none of theirs is ever swept.
RESERVED = ("check-", "probe-")


@dataclass(frozen=True)
class Row:
    name: str
    label: str
    description: str
    created_from: str
    created_at: float
    updated_at: float


def invalid_name(name: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
    """Why `name` cannot name a new ref, or ''. Shipped to the form, so it refuses as it types."""
    if not name:
        return "a name is required"
    if not NAME.match(name):
        return "use lowercase letters, digits and hyphens, starting with a letter, at most 40"
    if name.startswith(RESERVED):
        return f"{name!r} starts with a prefix praxis keeps for its own short-lived refs"
    if name in taken:
        return f"{name!r} already exists"
    return ""


async def rows() -> dict[str, Row]:
    async with db.connect() as conn:
        found = await conn.execute(sa.select(db.refs))
    return {row["name"]: Row(**row) for row in found.mappings()}


async def get(name: str) -> Row | None:
    return (await rows()).get(name)


async def create(name: str, *, label: str = "", description: str = "", created_from: str = ""):
    now = time.time()
    async with db.connect() as conn:
        await conn.execute(
            sa.insert(db.refs).values(
                name=name,
                label=label,
                description=description,
                created_from=created_from,
                created_at=now,
                updated_at=now,
            )
        )


async def delete(name: str) -> None:
    """Drop the row. Chats and boards naming the ref keep naming it: they were made on it, and
    which ref they move to is for whoever opens one next to choose."""
    async with db.connect() as conn:
        await conn.execute(sa.delete(db.refs).where(db.refs.c.name == name))


async def pinned(name: str) -> str:
    """The ref a new chat or board is made on: the one asked for, or the default as it is now."""
    return name or await default()


async def pin_blank() -> int:
    """Name the default on every chat and board that stores `''`, which followed the default
    before each was pinned to one ref. Run at startup; once nothing is blank it does nothing."""
    name = await default()
    async with db.connect() as conn:
        chats = await conn.execute(
            sa.update(db.chats)
            .where(db.chats.c.ref == "", db.chats.c.kind != "model")
            .values(ref=name)
        )
        boards = await conn.execute(
            sa.update(db.dashboards).where(db.dashboards.c.ref == "").values(ref=name)
        )
    return (chats.rowcount or 0) + (boards.rowcount or 0)


async def default() -> str:
    """The ref `''` means: the pointer, or `main` when it was never moved.

    Not checked against the store -- `ModelStore.resolve` does that, and falls back to `main` for
    a pointer naming a ref the store no longer has."""
    return str((await connection.state()).get("default_ref") or MAIN)


async def set_default(name: str) -> None:
    await connection.save_state({"default_ref": name})


async def boards_on(name: str) -> list[str]:
    """The titles of the boards made on this ref, which deleting or deploying it warns about."""
    async with db.connect() as conn:
        found = await conn.execute(
            sa.select(db.dashboards.c.title)
            .where(db.dashboards.c.ref == name)
            .order_by(db.dashboards.c.title)
        )
    return list(found.scalars())


async def chats_on(name: str) -> int:
    """How many question chats were made on this ref."""
    async with db.connect() as conn:
        found = await conn.execute(
            sa.select(sa.func.count())
            .select_from(db.chats)
            .where(db.chats.c.ref == name, db.chats.c.kind != "model")
        )
    return int(found.scalar_one())
