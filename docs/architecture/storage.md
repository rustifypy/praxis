# Storage

## One file, one schema

`core/db.py` declares every table this process creates (SQLAlchemy `metadata`), and `DATA_DIR/praxis.db`
(`~/.praxis/praxis.db`) holds all of them:

| Tables | Accessors |
|---|---|
| `chats`, `events` — the transcript | `core/transcript.py` |
| `results` — full rows of a query result | `core/transcript.py` |
| `dashboards`, `tiles`, `layouts`, `runs`, `tile_results` — dashboards | `core/boards.py` |
| `deployment` — one row (`CHECK id = 1`): the two addresses, their tokens and Cube's secret | `core/deployment.py` |
| `warehouses` — one row per **Warehouse**: settings, the *names* of its secrets, steps, cached introspection, last check | `core/warehouses.py` |
| `refs` — a ref's label, description and what it was copied from | `core/refs.py` |
| `mcp` — one MCP connection per ref: enabled flag and token | `core/access.py` |
| `checkpoints`, `writes` — LangGraph | LangGraph's sqlite saver |

`core.db.engine` is the one opener — one cached engine per file — so `PRAGMA foreign_keys=ON` cannot drift; the file runs in
WAL mode because the checkpointer shares it. It is chmod `600` because the `deployment` row
holds the secrets the hand-over is minted with. A warehouse's password is not in it: only its
name is, in `warehouses.secrets`.

**Accessors live beside the schema**, one module per group. A module belongs in `core` when it
needs nothing from above, and a table's accessors never do.

## The schema version

The file is stamped with `core.db.SCHEMA_VERSION`; one made by another version is refused at
startup with the steps to start fresh.

## A file is not a row

An uploaded CSV, a script's chart and a file's profile live in the **sandbox service's** volume,
one directory per chat, with no table — a row would only ever be a stale copy of `ls`.

Everything about an Agent — definition, runs, event logs, artifacts, Gate state — is files under
`AGENTS_DIR`. See [the Agent engine](agent-engine.md#the-folder-is-the-state).

## Elsewhere in `DATA_DIR`

- `jobs.lock` — one model-build job at a time, machine-wide.
- `drafts/<ref>/` — the model editor's working copy of each ref.
