"""Whether something other than the portal may call the agent's read-only tools, on which ref,
and with what.

One row per connection, keyed by the ref it reads: `''` is the default's, created with a fresh
token the first time access is asked for, so a fresh install has one to show rather than a blank
panel and a button. Another ref gets a connection when someone switches one on for it. A token
names its ref, so a client holding one can never be pointed at another ref's model.

It lives here rather than beside the MCP routes because it *is* a table — `web/` was the only
tier doing SQLAlchemy, which made it the only tier that could not be read without knowing the
schema.

Off is the meaningful state: a token opens its ref's warehouses to whatever holds it. **Rotating
is destructive on purpose.** It invalidates every config already pasted anywhere, which is how
access is taken back — the panel says so before the button is pressed.
"""

import secrets
import time
from dataclasses import dataclass

from sqlalchemy import delete as remove
from sqlalchemy import insert, select, update

from .config import settings
from .db import connect
from .db import mcp as row


@dataclass
class Access:
    """One connection, as the request guard sees it.

    Held on `app.state.mcp`, keyed by ref, and written through, so the guard tests in-memory
    copies per request rather than opening the database on every tool call.
    """

    enabled: bool
    token: str
    ref: str = ""


async def load() -> dict[str, Access]:
    """Every connection by ref, creating the default's with a fresh token if this install has
    none.

    Callers must run after `db.create_tables()`, which is what creates the table — there is no
    migration mechanism, so this cannot create it lazily and be sure of the schema.
    """
    async with connect(settings.db_path) as db:
        found = await db.execute(select(row.c.ref, row.c.enabled, row.c.token))
        out = {
            stored["ref"]: Access(
                enabled=bool(stored["enabled"]), token=stored["token"], ref=stored["ref"]
            )
            for stored in found.mappings()
        }
    if "" not in out:
        out[""] = await create("")
    return out


async def create(ref: str) -> Access:
    """A new connection for a ref, on, with a fresh token."""
    access = Access(enabled=True, token=secrets.token_urlsafe(24), ref=ref)
    now = time.time()
    async with connect(settings.db_path) as db:
        await db.execute(
            insert(row).values(
                ref=ref,
                enabled=int(access.enabled),
                token=access.token,
                created_at=now,
                updated_at=now,
            )
        )
    return access


async def save(access: Access) -> None:
    """Write the in-memory copy back. Never reads: the caller holds the truth for this process."""
    async with connect(settings.db_path) as db:
        await db.execute(
            update(row)
            .where(row.c.ref == access.ref)
            .values(enabled=int(access.enabled), token=access.token, updated_at=time.time())
        )


async def delete(ref: str) -> None:
    """A deleted ref's connection goes with it; its token answers 401 from then on."""
    async with connect(settings.db_path) as db:
        await db.execute(remove(row).where(row.c.ref == ref))


def granted(connections: dict[str, Access], authorization: str) -> Access | None:
    """The enabled connection a bearer header names, or None. Asked by the request guard and by
    every tool call, so a connection switched off or deleted stops answering at once rather than
    when a session ends. Every token is compared, so timing says nothing about which matched."""
    offered = (
        authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else ""
    )
    found = None
    for access in connections.values():
        if offered and secrets.compare_digest(offered, access.token) and access.enabled:
            found = access
    return found
