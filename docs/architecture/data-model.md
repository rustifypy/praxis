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
   next needs onto the `deployment` row.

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
like any other ref; the **default ref** (a pointer on the deployment row) is what a chat, a
dashboard, a Run and a build use when they name none. See
[decision 0011](../adr/0011-refs-are-saved-whole.md).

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
