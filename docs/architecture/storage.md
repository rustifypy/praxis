# Storage

## One file, one schema

`core/db.py` declares every table this process creates (SQLAlchemy `metadata`), and `DATA_DIR/praxis.db`
(`~/.praxis/praxis.db`) holds all of them:

| Tables | Accessors |
|---|---|
| `chats`, `events` — the transcript | `core/transcript.py` |
| `results` — full rows of a query result | `core/transcript.py` |
| `dashboards`, `tiles`, `layouts`, `runs`, `tile_results` — dashboards | `core/boards.py` |
| `deployment` — one row (`CHECK id = 1`): the two addresses, their tokens, Cube's secret, and its state (`pending_apply`, `default_ref`) | `core/deployment.py` |
| `warehouses` — one row per **Warehouse**: settings, the *names* of its secrets, steps, cached introspection, last check | `core/warehouses.py` |
| `refs` — a ref's label, description and what it was copied from. The store is the list of refs; a ref with no row is shown under its name | `core/refs.py` |
| `mcp` — one MCP connection per ref (`''` is the default's): enabled flag and token | `core/access.py` |
| `providers` — one row per language-model provider tested in Setup › Assistant: its model, options, key and when it last answered | `core/preferences.py` |
| `preferences` — one row (`CHECK id = 1`): the chosen model, reasoning and the limits, holding only what differs from the defaults | `core/preferences.py` |
| `checkpoints`, `writes` — LangGraph | LangGraph's sqlite saver |

`core.db.connect` is the one opener — a transaction over one cached engine per file — so
`PRAGMA foreign_keys=ON` cannot drift; the file runs in WAL mode because LangGraph's checkpointer
holds its own connections on it. It is chmod `600` because the `deployment` row
holds the secrets the hand-over is minted with, and `providers` the language-model keys. A
warehouse's password is not in it: only its name is, in `warehouses.secrets`.

**What is stored, the environment can override.** `preferences.current()` and
`preferences.options()` resolve default → stored → environment on every read, so a value set in
the environment wins and Setup shows it locked. `Settings` holds only those overrides, plus the
four settings needed before the file can be opened.

**Accessors live beside the schema**, one module per group. A module belongs in `core` when it
needs nothing from above, and a table's accessors never do.

## The schema version

The file carries `core.db.SCHEMA_VERSION` in `PRAGMA user_version`. A file that has tables and
another version is refused — by the launcher before the server starts (`db.refusal`), and by
`create_tables` — with the steps to start fresh: stop praxis, delete `praxis.db`, its `-wal` and
`-shm` files and `drafts/`, start praxis, re-download and re-run both hand-overs (new secrets are
minted), and reconfigure every MCP client.

Bump it whenever a column changes: `create_all` adds a new table but never a new column, so the
failure is a message at startup rather than a missing column at the first query.

## A file is not a row

An uploaded CSV, a script's chart and a file's profile live in the **sandbox service's** volume,
one directory per chat, with no table — a row would only ever be a stale copy of `ls`.

Everything about an Agent — definition, runs, event logs, artifacts, Gate state — is files under
`AGENTS_DIR`. See [the Agent engine](agent-engine.md#the-folder-is-the-state).

## Elsewhere in `DATA_DIR`

- `jobs.lock` — one model-build job at a time, machine-wide.
- `drafts/<ref>/` — the model editor's working copy of each ref.
