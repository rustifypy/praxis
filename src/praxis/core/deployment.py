"""The one semantic deployment this portal hands over, as a row and as a dataclass.

The row is addresses and secrets: where the model store and the sandbox answer, and the secrets
their compose files are rendered with. The warehouses Cube reads are rows of their own
(`core.warehouses`), so connecting a second one never touches this row's secrets.

Functions and not a store class: the only state one held was a path, every caller in the app
used the default, and nothing ever substituted a double for it. `id = 1` is enforced by a CHECK
rather than by convention — there is one deployment, so there is one row.
"""

import secrets
import time
from dataclasses import dataclass, fields

import sqlalchemy as sa

from . import db

ROW = 1
MAIN = "main"

# The sandbox's contract. The model store is a separate product and reports none.
CONTRACT = 1


@dataclass
class Deployment:
    store_url: str = ""
    store_token: str = ""
    api_secret: str = ""
    sandbox_url: str = ""
    sandbox_token: str = ""

    @property
    def deployed(self) -> bool:
        return bool(self.store_url)

    # There is no `onboarded` here. Setup finishes with a built model, which is a fact about the
    # model store rather than about this row — `evidence.onboarded` asks both questions.


async def current() -> Deployment | None:
    async with db.connect() as conn:
        found = await conn.execute(sa.select(db.deployment).where(db.deployment.c.id == ROW))
    stored = found.mappings().first()
    if stored is None:
        return None
    # By name, so a column the dataclass does not carry — `state`, the timestamps — is left
    # where it is rather than arriving as an unexpected argument.
    return Deployment(**{f.name: stored[f.name] for f in fields(Deployment)})


async def ensure() -> Deployment:
    """The row, created with freshly minted secrets if there is none yet.

    Called when the first warehouse is added: the secrets are what the hand-over is rendered
    with, so they exist from the moment there is something to hand over, and are never minted
    again while the row lives — re-minting would orphan a deployment already running."""
    now = time.time()
    minted = Deployment(
        api_secret=secrets.token_urlsafe(36),
        store_token=secrets.token_urlsafe(32),
        sandbox_token=secrets.token_urlsafe(32),
    )
    async with db.connect() as conn:
        # `OR IGNORE` and not a read-then-insert, so two first adds cannot both mint.
        await conn.execute(
            sa.insert(db.deployment)
            .prefix_with("OR IGNORE")
            .values(id=ROW, **minted.__dict__, state={}, created_at=now, updated_at=now)
        )
    found = await current()
    assert found is not None
    return found


async def patch(
    *,
    store_url: str | None = None,
    sandbox_url: str | None = None,
) -> None:
    # Patch semantics: None leaves a column alone. Not `update`, which is SQLAlchemy's. Only the
    # addresses: the secrets are minted once, by `ensure`.
    changed = {
        column: value
        for column, value in (("store_url", store_url), ("sandbox_url", sandbox_url))
        if value is not None
    }
    if changed:
        async with db.connect() as conn:
            await conn.execute(
                sa.update(db.deployment)
                .where(db.deployment.c.id == ROW)
                .values(**changed, updated_at=time.time())
            )


async def state() -> dict:
    async with db.connect() as conn:
        found = await conn.execute(
            sa.select(db.deployment.c.state).where(db.deployment.c.id == ROW)
        )
    return found.scalar_one_or_none() or {}


async def save_state(patched: dict) -> None:
    """Set top-level keys of `state`, in one statement.

    A `json_set` rather than a read and a write: two writers to different keys — a check
    clearing one warehouse while an edit marks another — would otherwise lose one of the two."""
    await db.set_keys(db.deployment, db.deployment.c.id == ROW, "state", patched)


# --- what the running deployment has not been told yet -------------------------
#
# `pending_apply` is `{key: {since, removed}}`. A key is added there when its credentials change
# (`since`) or it is removed (`removed`); whether a `since` is still owed is derived on read, from
# the warehouse's last check, so clearing never has to write.


async def mark_pending(key: str, *, removed: bool = False) -> None:
    entry = {"removed": True} if removed else {"since": time.time()}
    await db.set_keys(
        db.deployment, db.deployment.c.id == ROW, "state", {f"pending_apply.{key}": entry}
    )


async def forget_pending(keys: list[str]) -> None:
    if not keys:
        return
    async with db.connect() as conn:
        await conn.execute(
            sa.update(db.deployment)
            .where(db.deployment.c.id == ROW)
            .values(
                state=sa.func.json_remove(
                    db.deployment.c.state, *(f'$.pending_apply."{key}"' for key in keys)
                ),
                updated_at=time.time(),
            )
        )


def pending(state: dict, checks: dict[str, dict]) -> dict[str, dict]:
    """Which keys the running deployment still owes, from `state` and each key's last check.

    A `since` is settled by a check that passed and started after it: that check reached the
    warehouse through the running Cube, so the running Cube has the credentials."""
    owed = {}
    for key, entry in (state.get("pending_apply") or {}).items():
        if entry.get("removed"):
            owed[key] = entry
            continue
        check = checks.get(key) or {}
        if not (check.get("status") == "ok" and check.get("started_at", 0) > entry.get("since", 0)):
            owed[key] = entry
    return owed
