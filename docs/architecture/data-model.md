# The data model

## Generating it — `modelstore/modelgen/`

Four stages, each runnable and re-runnable alone: `read` → `cubes` → `describe` → `views`.
`read` caches an `Introspection` rather than writing model files. There is deliberately no
`connect` step — connecting is a form; a step records that something *ran*.

Three invariants:

1. **The LLM returns decisions, never YAML.** Pydantic objects via `with_structured_output`,
   checked against a menu derived from the introspection.
2. **Cube is the validator.** A model goes to the real Cube, and Cube says what is
   wrong. Do not write a YAML checker.
3. **Nothing survives only in memory.** Steps run minutes or days apart; each writes what the
   next needs onto the warehouse's row in `warehouses`.

`steps.action` is the only way to run a stage. `publish.install` is the only way a model reaches
Cube, non-destructively:

```mermaid
flowchart LR
    A[store the whole model<br/>on a new check-&lt;hex&gt;] --> D{check at<br/>the check ref}
    D -- compiles --> E[deploy it to the target ref<br/>as its next rev, delete the check ref]
    D -- refused --> F[keep it, read-only — the newest<br/>survives the sweep; the target did not move]
```

A build is a **Deploy** with a stricter check (`publish.check` probes every member), so it goes
through the same `editing.refs.deploy` as the editor and waits for the same per-ref lock.

## Editing it — `modelstore/editing/`, `llm_turn/tools/editor.py`, `api/ide/`

**Refs are peers, deployed whole.** None is made from another after it is created, none is merged
into another, and the store keeps only each ref's current revision. `main` is edited and deployed
like any other ref. A chat, a dashboard and an Agent are each made on one ref and stay on it; the
**default ref** (a pointer on the deployment row) is only what a new one starts on, and what a
build or an MCP connection uses when it names none. See [why refs are whole](#why-refs-are-whole).

The default is `default_ref` in the deployment row's state, read by `core.refs.default()` (`main`
when it was never moved). `ModelStore.resolve("")` is the only way a caller turns "no ref named"
into a store ref, and it falls back to `main` when the pointer names a ref the store no longer
has. A new chat or board copies the default in by name (`core.refs.pinned`), so moving the
default moves nothing already made; at startup `refs.pin_blank` and `revise.pin_ref` name the
default on any chat, board or `agent.yml` that still names none. What a chat makes is made on the
chat's ref: a board from a question chat, an Agent from an agent chat.

A deployment holds up to sixteen refs (`refs.MAX_REFS`). The `refs` table holds only a ref's
label, description and what it was copied from; the store is the list of refs, and a store ref
with no row is shown under its own name.

**Deleting a ref** is refused for `main`, for the default, and while a build is writing it.
Without `confirm` the route answers what uses it. With it, under the ref's lock, the ref's row,
its MCP connection, its editor chats and their checkpoints, its draft and the store ref go. The
chats, boards and Agents made on it are moved nowhere: they keep naming it, open with a notice,
and are the one case where something holding work may choose another ref
(`api/support/state.gone` is the test).

**Throwaway refs** — `check-<hex>` for a model compiled before anything serves it,
`probe-<key>-<hex>` for a warehouse read through probe cubes — match `client.THROWAWAY`, are
hidden from every route by `client.hidden`, and cannot be made by hand (`refs.RESERVED`). Each is
deleted by the code that made it; one left by a crash is swept at the start of the next job
(`workspace.sweep`), which keeps the newest `check-` ref so a model Cube refused stays readable at
`GET /api/ide/refs/{ref}/rejected`.

**A ref being edited has a draft on this machine, and the draft is the current model.**
`editing/drafts.py` keeps two trees per ref under `DATA_DIR/drafts/<ref>`: `origin/` as the store
had it at the revision it was opened from, `model/` as being edited, plus `origin.json` with that
revision. That makes "what have I changed" and "put it back" answerable without the store, and
staleness a revision comparison.

`workspace.py` is the one door for routes and editor tools:

| Entry point | Does | UI |
|---|---|---|
| `stage` | tiers 1–2, writes nothing. `write`/`delete` are an overlay for a proposal not yet written | — |
| `validate` | tiers 1–3 plus what it newly breaks in saved queries, on a throwaway ref it then deletes | **Validate** |
| `deploy` | the same, then the whole draft stored as the ref's next revision under its lock | **Deploy** |

`editing/refs.deploy` is what both `deploy` and a build call, in five steps: store the model on a new
`check-<hex>` (`if_rev=0`, so it must not exist); check it there; compare saved queries against
what was already broken; under the ref's process-wide lock, store it on the ref with `if_rev` set
to the revision the draft was opened at; delete the check ref. A 409 from the store at step four
is someone else's deploy, and the draft is kept, marked stale. A second deploy of the same ref while
one holds the lock is answered busy, never queued behind it; a build waits.

Everything is set-shaped: a change spanning two files cannot compile one at a time. Cubes are
append-only; views are freely rewritable.

## Why refs are whole

The store keeps each ref as immutable snapshots and a revision number, and takes a model in one
request: `PUT /refs/{ref}/model {files, if_rev}`. A ref is made by copying another once; nothing
relates them afterwards.

- **Nothing needs history.** No screen shows a log or reverts a revision, so there is no
  version control in the store — no branch, commit or merge, which for generated YAML would
  conflict on files nobody touched.
- **The model is compiled whole.** Cube compiles every file of a ref together, so a change is
  only ever judged as a whole model. Storing it whole makes the unit checked and the unit written
  the same, and one request cannot be interrupted half way.
- **Many warehouses need peers, not a trunk.** A ref per audience or warehouse set is a copy that
  chats, boards and Agents are made on, not a branch waiting to return to `main`.
- **Optimistic concurrency is enough.** `if_rev` turns a deploy over someone else's into a 409
  that keeps the draft; a per-ref lock turns two deploys from this portal into "busy".

What is given up: "what did this ref look like last week" has no answer, and a change made on a
copy reaches `main` only by making the same edit there. Do not add a merge between refs; if two
need to converge, deploy one of them.

## One Cube, many warehouses

A deployment holds up to eight **Warehouses** (`warehouses.MAX_WAREHOUSES`), each keyed by an
immutable **Key**, and one Cube serves them all as data sources (`CUBEJS_DATASOURCES` plus
`CUBEJS_DS_<KEY>_*`). Every cube and view is named `<key>_<name>`, lives under `cubes/<key>/` or
`views/<key>/`, and carries `data_source: <key>`.

- **One Cube, not one per warehouse.** One per warehouse would mean a store, a JWT and a compose
  project each, and a router in front of a chat spanning them. Cube already routes per cube by
  `data_source`, so there is one address and one gate.
- **The key is in the name, the path and the data source**, so the gate, the prompts, the model
  page and a removal answer "whose is this" the same way (`definitions.warehouse_of`); `sql_alias`
  keeps the prefix out of SQL, and the Label changes freely because nothing points at it.
- **A query reads one warehouse.** Cube cannot join across data sources, so the gate refuses two
  at tier 2 and points at a lookup or the sandbox
  ([across warehouses](query-gate.md#across-warehouses)); a join or `join_path` into another
  warehouse is refused at edit time.
- **Removing is a plan, then a job.** `DELETE` answers what it affects and a `removal_id`; only
  that id starts the job, so what was confirmed is what runs, and a failure part way is finished by
  **Retry**. Agents' files are listed, never edited.

What is given up: no cross-warehouse join in one query (a lookup or the sandbox does it), and
Cube's required `default` data source, which the hand-over declares type-only. `default` is
therefore not a legal Key.

## What changed in a warehouse — `modelgen/drift.py`

Two pure functions over a ref's model files and the introspection `read` cached, so the
warehouse page (`GET /api/onboarding/warehouses/{key}/drift`) can ask as often as it likes
without touching the warehouse or Cube:

- `compare` lists new and missing tables and columns. It reads each cube's `sql_table` and its
  `{CUBE}.` references off the YAML, so a cube someone extended by hand is compared as it is; a
  cube defined by a `sql:` query has no one table and is listed as such.
- `additions` returns the files that add what is new: a new table as the cube `build.cube` would
  have emitted, a new column appended to its cube's `dimensions` round-trip, so comments and hand
  edits survive.

What it adds lands in the ref's **draft**, never a deploy — adding is an edit, and the editor is
where an edit is reviewed. What disappeared is reported with everything that names it and never
removed: cubes are append-only, and what replaces a dropped column is a judgment.

A re-read must not be answered from Cube's result cache, which is keyed on the SQL, so each probe
carries a predicate naming its own ref (the store's REST door refuses `renewQuery`).

## Cube behaviours that forced the design

- **Cube compiles every `*.yml` under the model mount**, not just `cubes/` and `views/`. One stray
  YAML elsewhere takes it to zero cubes, so other paths are refused.
- **A model change is live within seconds, with no restart.** `cube.py` keys the compiled-model
  cache on `<ref>@<rev>`. This is why the edit gate runs *before* the write.
- **Cube qualifies a single-identifier `sql:` but passes an expression through verbatim**, so
  `quantity * unit_price` breaks once a join is involved. `decide.qualify_expression` adds
  `{CUBE}.`.
- **`CUBEJS_DEV_MODE=true` disables JWT verification.** Catalog reads come from
  `information_schema` instead of the dev-mode endpoint.
- **Production Cube refuses to query without Cube Store.**
- **A stored `dateRange` is not a window.** Cube resolves `"last 30 days"` at execution time;
  `LoadResult.resolved_ranges` reads back what it chose.
