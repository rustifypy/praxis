"""The warehouses the one Cube serves, one row each, keyed by the name their cubes carry.

The key is the identity everywhere downstream: the hand-over decorates a warehouse's variables
with it (`CUBEJS_DS_<KEY>_…`), every cube it generates is named `<key>_…` and lives under
`cubes/<key>/`, and `definitions.warehouse_of` reads it back off a name. So it is short, has no
`_` (the separator), and is fixed once added; the label is what a person reads.

Every write to `steps`, `state` and `last_check` sets one sub-key in one statement, so a check and
a rebuild of one warehouse never overwrite each other.
"""

import json
import re
import time
import uuid
from dataclasses import dataclass, field

import sqlalchemy as sa

from . import db
from . import deployment as deployment_row

KEY = re.compile(r"^[a-z][a-z0-9]{0,9}$")

# `default` is the data source Cube itself requires and the hand-over declares type-only.
RESERVED = frozenset({"default"})

# Not offered: `jdbc` needs a driver class and a jar nobody can hand over in a form, and
# `materialize` is gone from Cube's drivers in this version.
REFUSED_DRIVERS = frozenset({"jdbc", "materialize"})

# Variables Cube reads only undecorated, for every data source at once. Accepting one on a
# warehouse would silently change every other warehouse's behaviour.
UNDECORATED_ONLY = frozenset(
    {
        "CUBEJS_DB_QUERY_LIMIT",
        "CUBEJS_DB_QUERY_DEFAULT_LIMIT",
        "CUBEJS_DB_QUERY_STREAM_HIGH_WATER_MARK",
        "CUBEJS_DB_FETCH_COLUMNS_BY_ORDINAL_POSITION",
    }
)

# Settings whose values this portal never stores: a password, a token, a key. The hand-over names
# each as a variable that the `.env` beside it supplies, so the value lives only with the
# deployment that uses it, and nothing here can leak what it never had.
SECRET = re.compile(r"PASS|SECRET|TOKEN|CREDENTIALS|PRIVATE_KEY")

# Every warehouse is a data source in one Cube and one hand-over, read on every compile; past a
# handful the compose file and the Data page stop being something a person reads at a glance.
MAX_WAREHOUSES = 8


@dataclass
class Warehouse:
    key: str
    driver: str
    label: str = ""
    description: str = ""
    settings: dict[str, str] = field(default_factory=dict)
    secrets: list[str] = field(default_factory=list)
    removing: bool = False
    steps: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    last_check: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.label or self.key

    @property
    def modelled(self) -> bool:
        """Whether a build has ever installed this warehouse's cubes. Its driver is fixed from
        then on: every generated name and quoted identifier was decided for that driver."""
        return "bodies" in self.state


def valid_key(key: str) -> str:
    """Why `key` cannot name a warehouse, or ""."""
    if key in RESERVED:
        return f"{key!r} is reserved"
    if not KEY.match(key):
        return (
            "a key is a lowercase letter followed by up to nine lowercase letters or digits — "
            "no underscores, since the key is what every cube name starts with"
        )
    return ""


def refused_variables(values: dict[str, str]) -> list[str]:
    return sorted(name for name in values if name in UNDECORATED_ONLY)


def split(values: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """(what may be stored, what may not) — the second is said once and then forgotten."""
    secret = {name: value for name, value in values.items() if SECRET.search(name)}
    return {name: value for name, value in values.items() if name not in secret}, secret


def _of(row) -> Warehouse:
    return Warehouse(
        key=row["key"],
        driver=row["driver"],
        label=row["label"],
        description=row["description"],
        settings=row["settings"] or {},
        secrets=row["secrets"] or [],
        removing=bool(row["removing"]),
        steps=row["steps"] or {},
        state=row["state"] or {},
        last_check=row["last_check"] or {},
    )


async def listed() -> list[Warehouse]:
    """Every row, a `removing` one included, in the order they were added."""
    async with db.connect() as conn:
        found = await conn.execute(sa.select(db.warehouses).order_by(db.warehouses.c.created_at))
    return [_of(row) for row in found.mappings()]


async def get(key: str) -> Warehouse | None:
    async with db.connect() as conn:
        found = await conn.execute(sa.select(db.warehouses).where(db.warehouses.c.key == key))
    row = found.mappings().first()
    return _of(row) if row else None


async def known_keys() -> set[str]:
    """The keys a model may name. A warehouse being removed is not one of them."""
    return {found.key for found in await listed() if not found.removing}


async def removed_keys() -> set[str]:
    """Keys whose files must go: removed and not yet applied, or being removed now."""
    pending = (await deployment_row.state()).get("pending_apply") or {}
    gone = {key for key, entry in pending.items() if entry.get("removed")}
    return gone | {found.key for found in await listed() if found.removing}


async def add(found: Warehouse) -> None:
    now = time.time()
    async with db.connect() as conn:
        await conn.execute(
            sa.insert(db.warehouses).values(
                key=found.key,
                label=found.label,
                description=found.description,
                driver=found.driver,
                settings=found.settings,
                secrets=found.secrets,
                removing=0,
                steps={},
                state={},
                last_check={},
                created_at=now,
                updated_at=now,
            )
        )


async def update(
    key: str,
    *,
    label: str | None = None,
    description: str | None = None,
    driver: str | None = None,
    settings: dict[str, str] | None = None,
    secrets: list[str] | None = None,
) -> None:
    changed = {
        column: value
        for column, value in (
            ("label", label),
            ("description", description),
            ("driver", driver),
            ("settings", settings),
            ("secrets", secrets),
        )
        if value is not None
    }
    if changed:
        await _write(key, changed)


async def reset(key: str) -> None:
    """Forget everything a build and a check recorded: the warehouse is a different one now."""
    await _write(key, {"steps": {}, "state": {}, "last_check": {}})


async def save_step(key: str, step: str, payload: dict) -> None:
    await db.set_keys(db.warehouses, _row(key), "steps", {step: payload})


async def save_state(key: str, patched: dict) -> None:
    await db.set_keys(db.warehouses, _row(key), "state", patched)


# --- removal -----------------------------------------------------------------


async def begin_removal(key: str, tiles: list[str], refs: list[str]) -> None:
    """Mark the warehouse `removing` and store what was confirmed, in one statement: the tiles
    the person agreed to lose and the refs that held it then. From here on its key is no longer
    one a model may name, so a save that would bring its files back is refused."""
    removal = json.dumps({"tiles": tiles, "refs": refs})
    async with db.connect() as conn:
        await conn.execute(
            sa.update(db.warehouses)
            .where(_row(key))
            .values(
                removing=1,
                state=sa.func.json_set(db.warehouses.c.state, '$."removal"', sa.func.json(removal)),
                updated_at=time.time(),
            )
        )


async def abandon_removal(key: str) -> None:
    """Nothing was removed: the warehouse is whole again."""
    async with db.connect() as conn:
        await conn.execute(
            sa.update(db.warehouses)
            .where(_row(key))
            .values(
                removing=0,
                state=sa.func.json_remove(db.warehouses.c.state, '$."removal"'),
                updated_at=time.time(),
            )
        )


async def delete(key: str) -> None:
    async with db.connect() as conn:
        await conn.execute(sa.delete(db.warehouses).where(_row(key)))


# --- the check ---------------------------------------------------------------


async def forget_check(key: str) -> None:
    """Forget the last check: it was about settings that have since changed."""
    await _write(key, {"last_check": {}})


async def start_check(key: str) -> str:
    """Record a check as started, before anything is probed, and return its id."""
    check_id = uuid.uuid4().hex
    await _write(
        key,
        {
            "last_check": {
                "check_id": check_id,
                "status": "running",
                "detail": "",
                "started_at": time.time(),
            }
        },
    )
    return check_id


async def finish_check(key: str, check_id: str, status: str, detail: str) -> bool:
    """Write a check's result only if it is still the latest. The check that started first can
    finish last, and its answer is about settings that may since have changed."""
    async with db.connect() as conn:
        written = await conn.execute(
            sa.update(db.warehouses)
            .where(
                _row(key),
                sa.func.json_extract(db.warehouses.c.last_check, "$.check_id") == check_id,
            )
            .values(
                last_check=sa.func.json_set(
                    db.warehouses.c.last_check,
                    "$.status",
                    status,
                    "$.detail",
                    detail,
                    "$.finished_at",
                    time.time(),
                ),
                updated_at=time.time(),
            )
        )
    return bool(written.rowcount)


def _row(key: str):
    return db.warehouses.c.key == key


async def _write(key: str, changed: dict) -> None:
    async with db.connect() as conn:
        await conn.execute(
            sa.update(db.warehouses).where(_row(key)).values(**changed, updated_at=time.time())
        )
