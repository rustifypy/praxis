"""Refs as this machine labels them, and which one is the default.

**The store is the list; this table is only labels.** A ref exists when the model store has it,
and one with no row here is shown under its name. So a database deleted without the store's
volume loses labels, never refs.

Rows and the pointer only. Whether the store *has* a ref is a store question, so the one place a
consumer's ref becomes a store ref is `ModelStore.resolve`, a tier up: `core` cannot ask the
store.

A consumer stores a ref name, and `''` means "the default": the pointer is read when the
consumer binds, never copied into it, so moving the default moves every consumer at once.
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


async def update(name: str, *, label: str | None = None, description: str | None = None) -> None:
    """Upsert: a ref the store has but this table does not gets its row on first edit."""
    now = time.time()
    current = await get(name)
    async with db.connect() as conn:
        if current is None:
            await conn.execute(
                sa.insert(db.refs).values(
                    name=name,
                    label=label or "",
                    description=description or "",
                    created_from="",
                    created_at=now,
                    updated_at=now,
                )
            )
            return
        changed = {
            column: value
            for column, value in (("label", label), ("description", description))
            if value is not None
        }
        await conn.execute(
            sa.update(db.refs).where(db.refs.c.name == name).values(**changed, updated_at=now)
        )


async def delete(name: str) -> int:
    """Drop the row and move every chat and board on the ref to the default, in one
    transaction. Returns how many chats and boards moved."""
    async with db.connect() as conn:
        moved = await conn.execute(
            sa.update(db.chats)
            .where(db.chats.c.ref == name, db.chats.c.kind != "model")
            .values(ref="")
        )
        boards = await conn.execute(
            sa.update(db.dashboards).where(db.dashboards.c.ref == name).values(ref="")
        )
        await conn.execute(sa.delete(db.refs).where(db.refs.c.name == name))
    return (moved.rowcount or 0) + (boards.rowcount or 0)


async def default() -> str:
    """The ref `''` means: the pointer, or `main` when it was never moved.

    Not checked against the store -- `ModelStore.resolve` does that, and falls back to `main` for
    a pointer naming a ref the store no longer has."""
    return str((await connection.state()).get("default_ref") or MAIN)


async def set_default(name: str) -> None:
    await connection.save_state({"default_ref": name})


async def boards_on(name: str, *, is_default: bool) -> int:
    """How many boards bind to this ref: by name, and the `''` ones when it is the default."""
    on = [name, ""] if is_default else [name]
    async with db.connect() as conn:
        found = await conn.execute(
            sa.select(sa.func.count()).select_from(db.dashboards).where(db.dashboards.c.ref.in_(on))
        )
    return int(found.scalar_one())


async def chats_on(name: str, *, is_default: bool) -> int:
    """How many question chats bind to this ref: by name, and the `''` ones when it is the
    default."""
    on = [name, ""] if is_default else [name]
    async with db.connect() as conn:
        found = await conn.execute(
            sa.select(sa.func.count())
            .select_from(db.chats)
            .where(db.chats.c.ref.in_(on), db.chats.c.kind != "model")
        )
    return int(found.scalar_one())
