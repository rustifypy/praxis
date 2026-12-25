"""One file, one metadata: every table this process creates.

SQLAlchemy Core and not the ORM, deliberately. Typed columns carry the JSON columns, so no
accessor hand-writes a `dumps`/`loads` pair or a row-mapper to undo one. What an ORM would add
on top is a session lifecycle, an identity map and lazy relationships, and the access patterns
here are all "by id" or "the children of one parent", so it would buy traversal that async
SQLAlchemy then makes you annotate anyway.

The file is stamped with `SCHEMA_VERSION`, and a file with another version is refused at startup
rather than half-working: `create_all` adds a new table but never a new column.
"""

import json
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    event,
)
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from .config import settings

metadata = MetaData()

# --- the transcript ----------------------------------------------------------

chats = Table(
    "chats",
    metadata,
    Column("id", String, primary_key=True),
    Column("title", String, nullable=False),
    Column("kind", String, nullable=False, default="question"),
    Column("ref", String, nullable=False, default=""),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)

events = Table(
    "events",
    metadata,
    Column("id", String, primary_key=True),
    Column("chat_id", String, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
    Column("turn_id", String, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("type", String, nullable=False),
    Column("data", JSON, nullable=False),
    Column("parent_id", String),
    Column("depth", Integer, nullable=False, default=0),
    Index("events_by_chat", "chat_id", "seq"),
)

results = Table(
    "results",
    metadata,
    Column("id", String, primary_key=True),
    Column("chat_id", String, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
    Column("turn_id", String, nullable=False),
    Column("columns", JSON, nullable=False),
    # `ROWS` is a SQLite keyword, which is why the column is `data` — as it is on `events`.
    Column("data", JSON, nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("created_at", Float, nullable=False),
    Index("results_by_chat", "chat_id"),
)

# --- dashboards --------------------------------------------------------------

dashboards = Table(
    "dashboards",
    metadata,
    Column("id", String, primary_key=True),
    Column("title", String, nullable=False),
    # The ref its tiles are asked of, fixed at creation; `''` is the default, resolved per request.
    Column("ref", String, nullable=False, default=""),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)

tiles = Table(
    "tiles",
    metadata,
    Column("id", String, primary_key=True),
    Column("dashboard_id", String, ForeignKey("dashboards.id", ondelete="CASCADE"), nullable=False),
    Column("title", String, nullable=False),
    Column("query", JSON, nullable=False),
    Column("chart", JSON, nullable=False),
    # Written on every tile and read by nothing: it is here because the feature needing it would
    # otherwise require exactly this column, and a column cannot be added later.
    Column("time_member", String, nullable=False, default=""),
    Column("deleted_at", Float),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
    Index("tiles_by_dashboard", "dashboard_id"),
)

layouts = Table(
    "layouts",
    metadata,
    Column(
        "dashboard_id", String, ForeignKey("dashboards.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("version", Integer, primary_key=True),
    Column("spec", JSON, nullable=False),
    Column("note", String, nullable=False, default=""),
    Column("created_at", Float, nullable=False),
)

runs = Table(
    "runs",
    metadata,
    Column("id", String, primary_key=True),
    Column("dashboard_id", String, ForeignKey("dashboards.id", ondelete="CASCADE"), nullable=False),
    Column("status", String, nullable=False),
    Column("errors", JSON, nullable=False, default=list),
    Column("started_at", Float, nullable=False),
    Column("finished_at", Float),
)

tile_results = Table(
    "tile_results",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, ForeignKey("runs.id", ondelete="CASCADE"), nullable=False),
    Column("tile_id", String, ForeignKey("tiles.id", ondelete="CASCADE"), nullable=False),
    Column("columns", JSON, nullable=False),
    # Null once pruned: the run and its row count survive, the rows do not.
    Column("data", JSON),
    Column("row_count", Integer, nullable=False),
    Column("resolved_ranges", JSON, nullable=False, default=dict),
    Column("duration_ms", Integer),
    Column("created_at", Float, nullable=False),
    Index("results_by_run", "run_id"),
)

Index("runs_by_dashboard", runs.c.dashboard_id, runs.c.started_at.desc())
Index("results_by_tile", tile_results.c.tile_id, tile_results.c.created_at.desc())

# --- agent access ------------------------------------------------------------

# One connection per ref an outside client may query; `''` is the default's, which always exists.
mcp = Table(
    "mcp",
    metadata,
    Column("ref", String, primary_key=True),
    Column("enabled", Integer, nullable=False, default=1),
    Column("token", String, nullable=False, unique=True),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)

# --- refs --------------------------------------------------------------------

# Labels only. The store is the list of refs; a ref with no row here is shown under its name, so
# a database deleted without the store's volume loses labels and never a ref.
refs = Table(
    "refs",
    metadata,
    Column("name", String, primary_key=True),
    Column("label", String, nullable=False, default=""),
    Column("description", String, nullable=False, default=""),
    # The ref it was copied from, for display only: no ref follows another.
    Column("created_from", String, nullable=False, default=""),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)

# --- the deployment ----------------------------------------------------------

deployment = Table(
    "deployment",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("store_url", String, nullable=False, default=""),
    Column("store_token", String, nullable=False, default=""),
    Column("api_secret", String, nullable=False, default=""),
    Column("sandbox_url", String, nullable=False, default=""),
    Column("sandbox_token", String, nullable=False, default=""),
    # `pending_apply` and `default_ref`: what the deployment owes and which ref `''` means.
    Column("state", JSON, nullable=False, default=dict),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
    CheckConstraint("id = 1"),
)

# One row per warehouse the one Cube serves, keyed by the name its cubes are prefixed with.
# `steps`, `state` and `last_check` are separate columns, written a sub-key at a time, so a check
# and a rebuild of one warehouse never overwrite each other.
warehouses = Table(
    "warehouses",
    metadata,
    Column("key", String, primary_key=True),
    Column("label", String, nullable=False, default=""),
    Column("description", String, nullable=False, default=""),
    Column("driver", String, nullable=False),
    # Undecorated `CUBEJS_*` names; the hand-over decorates them with the key. `settings` holds
    # values; `secrets` holds only the names of settings whose values are never stored here.
    Column("settings", JSON, nullable=False, default=dict),
    Column("secrets", JSON, nullable=False, default=list),
    Column("removing", Integer, nullable=False, default=0),
    Column("steps", JSON, nullable=False, default=dict),
    Column("state", JSON, nullable=False, default=dict),
    Column("last_check", JSON, nullable=False, default=dict),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)


# --- the assistant -----------------------------------------------------------

# One row per language-model provider someone has set up, so switching back to one keeps its
# key. `options` holds the provider's other fields (an endpoint, an API version); `api_key` is
# its own column because it is the one value no route ever returns. `checked_at` is the test
# call that let the row be stored, and `model` the model it was tested with.
providers = Table(
    "providers",
    metadata,
    Column("prefix", String, primary_key=True),
    Column("model", String, nullable=False, default=""),
    Column("options", JSON, nullable=False, default=dict),
    Column("api_key", String, nullable=False, default=""),
    Column("checked_at", Float),
    Column("updated_at", Float, nullable=False),
)

# Only what someone changed: a value equal to its default is never written, so a default moved
# in code reaches everyone who did not choose otherwise.
preferences = Table(
    "preferences",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("values", JSON, nullable=False, default=dict),
    Column("updated_at", Float, nullable=False),
    CheckConstraint("id = 1"),
)


# --- the version -------------------------------------------------------------

# Bumped by any change to the tables above, so a file made by another version is refused at
# startup. Recorded in `PRAGMA user_version`.
SCHEMA_VERSION = 2


class StaleDatabase(RuntimeError):
    """The database was made by another version of praxis."""


def stale_message(path: Path, found: int) -> str:
    drafts = path.parent / "drafts"
    return (
        f"{path} was made by another version of praxis (schema {found}, this one is "
        f"{SCHEMA_VERSION}). To start again: stop praxis, delete {path}, {path}-wal, "
        f"{path}-shm and {drafts}/, start praxis, then re-download and re-run both hand-overs "
        "(new secrets are minted) and reconfigure every MCP client."
    )


def refusal(path: Path | None = None) -> str:
    """Why this file cannot be opened, or "". Synchronous, for the launcher, which says so before
    the server starts rather than as a traceback out of the lifespan."""
    target = path or settings.db_path
    if not target.exists():
        return ""
    with sqlite3.connect(target) as conn:
        found = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()
    return stale_message(target, found) if tables[0] and found != SCHEMA_VERSION else ""


# --- opening it --------------------------------------------------------------

_ENGINES: dict[Path, AsyncEngine] = {}


def engine(path: Path) -> AsyncEngine:
    """One engine per file, cached — a pool, so a page that reads five tables opens one
    connection rather than five."""
    if path not in _ENGINES:
        path.parent.mkdir(parents=True, exist_ok=True)
        # `default=str` because a query's rows come from Cube and may hold a value json cannot
        # reach on its own. Without it a single date in a result set fails the whole write.
        built = create_async_engine(
            f"sqlite+aiosqlite:///{path}",
            json_serializer=lambda value: json.dumps(value, default=str),
        )

        @event.listens_for(built.sync_engine, "connect")
        def _pragmas(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            # Foreign keys are off by default in SQLite, and the cascades are the delete story.
            cursor.execute("PRAGMA foreign_keys = ON")
            # WAL because LangGraph's checkpointer holds its own raw aiosqlite connections on
            # this same file: a reader and a writer at once is a locked database otherwise, and
            # it would surface as an intermittently failing chat turn.
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA busy_timeout = 5000")
            cursor.close()

        _ENGINES[path] = built
    return _ENGINES[path]


@asynccontextmanager
async def connect(path: Path | None = None):
    """A connection in a transaction, committed on the way out — so nothing commits by hand.

    The path is settings' unless a caller says otherwise, which is one answer to "which database
    am I talking to" rather than two."""
    async with engine(path or settings.db_path).begin() as conn:
        yield conn


async def create_tables(path: Path | None = None) -> None:
    """Create every table, or refuse a file another version made.

    Decided before `create_all`: a new file and a file with no version recorded both read
    `user_version` 0, so the version alone cannot tell them apart. A file with no tables is
    new. LangGraph creates its own tables only on first use, and the lifespan does that after
    this, so a new file has none here.

    Also the file mode, because the mode is a property of *the file* -- the `deployment` row
    holds the secrets the hand-over is minted with -- rather than of whichever caller happens to
    create it.
    """
    target = path or settings.db_path
    async with engine(target).begin() as conn:
        found = (await conn.exec_driver_sql("PRAGMA user_version")).scalar_one()
        tables = (
            await conn.exec_driver_sql("SELECT count(*) FROM sqlite_master WHERE type = 'table'")
        ).scalar_one()
        if tables and found != SCHEMA_VERSION:
            raise StaleDatabase(stale_message(target, found))
        await conn.run_sync(metadata.create_all)
        if not tables:
            await conn.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")
    target.chmod(0o600)


async def set_keys(table: Table, where, column: str, patched: dict) -> None:
    """Set each dotted key of `patched` inside the JSON `column`, in one `json_set` statement.

    Never a read and a write: two writers to different sub-keys — a check of one warehouse and a
    rebuild of it, or two warehouses marked pending at once — would otherwise lose one write."""
    if not patched:
        return
    pairs: list = []
    for dotted, value in patched.items():
        # Every segment quoted, so a key is never read as path syntax.
        pairs += [
            "$." + ".".join(f'"{part}"' for part in dotted.split(".")),
            sa.func.json(json.dumps(value, default=str)),
        ]
    async with connect() as conn:
        await conn.execute(
            sa.update(table)
            .where(where)
            .values({column: sa.func.json_set(table.c[column], *pairs), "updated_at": time.time()})
        )
