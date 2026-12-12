# One Cube serves many warehouses, and a query reads one

A deployment used to be one warehouse: the deployment row held its driver and credentials, Cube
had one data source, and the model's files sat flat under `cubes/` and `views/`.

Now a deployment holds up to eight **Warehouses**, each a row of `warehouses` keyed by an
immutable **Key** (`^[a-z][a-z0-9]{0,9}$`, `default` reserved) with an editable **Label**. The
semantic hand-over declares each one as a Cube data source (`CUBEJS_DATASOURCES` plus
`CUBEJS_DS_<KEY>_*`), and one Cube serves them all. Every cube and view a build writes is named
`<key>_<name>`, lives at `cubes/<key>/` or `views/<key>/`, and carries `data_source: <key>`.

Why:

- **One Cube, not one per warehouse.** A Cube per warehouse would be a store, a JWT and a
  compose project per warehouse, and a chat spanning them would need a router in front. Cube
  already routes per cube by `data_source`; using it keeps one address (`store_url`) and one
  gate.
- **The key is in the name, the path and the data source.** A name says which warehouse a
  member reads without asking anything (`definitions.warehouse_of`), so the gate, the prompts,
  the served-model page and a removal all answer "whose is this" the same way. `sql_alias`
  keeps the prefix out of SQL. A label changes freely because nothing points at it.
- **A query reads one warehouse.** Cube cannot join across data sources, and a query that
  names two fails inside Cube with an error the agent cannot act on. The gate refuses it at
  tier 2, naming each member's key and the way round: query each, then combine in the
  sandbox (`export_result` and `run_python` in a chat, `extract` in a Phase). A join or a view's
  `join_path` into another warehouse is refused at edit time for the same reason.
- **Removing is a plan, then a job.** A warehouse reaches into every ref, every tile naming
  it, Agents' prepared queries and drafts. `DELETE` answers what it affects and a
  `removal_id`; only that id starts the job, so what was confirmed is what runs. The row is
  marked `removing` before anything is touched and deleted only once no ref holds the key, so
  a failure part way is finished by **Retry**, never forgotten. Agents' files are listed,
  never edited — they are someone's authored work in git.
- **The running deployment is told, not watched.** A changed or removed warehouse is
  **Pending** until the hand-over is re-run; the portal starts nothing, so "I've applied it"
  is the signal, followed by a check through the running Cube.

What is given up: no cross-warehouse join in one query (the sandbox does it), at most eight
warehouses (`warehouses.MAX_WAREHOUSES`, a bound on what one Cube is asked to hold), and Cube still requires an untyped
`default` data source, which the hand-over declares type-only.
