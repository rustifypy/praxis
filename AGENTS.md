# AGENTS.md

For anyone changing the code, person or coding agent.

`CONTEXT.md` is the glossary — what the domain words mean and which synonyms are wrong. Read it
before naming anything. The decisions a reader would otherwise try to "undo" are written where
they apply: why an **Agent** keeps its state in its folder, why no tool starts a **Run**, why the
**Canvas** stores nothing and why every **Phase** is a model turn are in
`docs/architecture/agent-engine.md`; why refs are whole and why a query reads one **Warehouse**
are in `docs/architecture/data-model.md`. This file is how the code fits together.

## Commands

```bash
make install                 # uv sync --all-groups --all-extras — every provider, which test_llm builds
make test                    # uv run pytest -q  — deterministic only: no containers, no LLM
make lint                    # ruff check + ruff format --check
make fmt                     # ruff format + ruff check --fix

make web-build               # build src/web/ into src/praxis/api/static/ (needs npm)
make web                     # web-build, then serve
make serve                   # uv run praxis — opens the portal in a browser with a token
make docs                    # serve docs/ (MkDocs Material via uvx); make docs-build is CI's --strict check

```

Single test / file / keyword:

```bash
uv run pytest tests/test_gate.py::test_valid_query_passes
uv run pytest tests/test_model_generation.py -q
uv run pytest -q -k dashboard
```

**`__main__.py` is a launcher, not a passthrough.** `praxis` takes no arguments — host, port and
`DATA_DIR` come from the environment or `.env`, so `WEB_PORT=8481 uv run praxis` moves it. It cannot be
replaced by `uvicorn praxis.api.server:app`: `api.server.TOKEN` is minted at import and the
launcher is the only thing that prints it, so pointing uvicorn at the app serves a portal nobody
can authenticate against. It prints with `print(..., flush=True)` because stdout is block-buffered
when redirected. `typer`/`rich` are deliberately absent.

**Nothing in the Makefile starts a service, and no service is built here.** The semantic layer
and the sandbox are published images released from their own repositories, brought up by whoever
owns them (`docker compose up -d`). Neither service's code nor a test of either is in this repo.
What this repo owns is the *clients* (`modelstore/`, `sandbox/`) and the
compose files it renders (`core/deployenv.py`). A second way to manage a deployment is a
second thing that can disagree with its compose file.

Which means **every image in a hand-over is pinned, and the pin is the only compatibility control
there is** — neither service reports a version handshake to check. `deployenv`'s `MODELSTORE_IMAGE`
and `SANDBOX_IMAGE` are the lines to move on an upgrade, and a mismatch surfaces as an error at the
first call, never at startup.

**The frontend build is not committed.** Vite hashes chunk names, so committing `api/static/`
collides on every branch; a fresh clone has no frontend and `praxis` answers 503 until
`make web-build`. It still builds *into* the package because `uv_build` ships only
`src/praxis`. `npm run dev` in `src/web/` gives hot reload against a running `praxis`.

## Layering — the load-bearing rule

Packages are tiered and **a package may import only its own tier or below**. This is not a
convention: `tests/test_layering.py` parses the import graph and asserts it, and a new top-level
package fails the suite until it is given a tier.

**Tier 1 is external integrations, and there are exactly two.** Everything process-local —
settings, the sqlite file *and every table's accessors*, the event format, the LLM builder, the job
runner, the deployment row and the hand-over it renders — is tier 0.

| tier | package | why it sits here |
|---|---|---|
| 0 | `core/` | settings, the sqlite file and the accessors over every table in it (`deployment`, `transcript`, `boards`, `preferences`), the event format, the LLM builder, the job runner, `deployenv`. Imports nothing else in the project — the moment that relaxes, `core` becomes a junk drawer |
| 1 | `modelstore/` | the model store, Cube behind it, the model it serves, and everything that generates or edits that model |
| 1 | `sandbox/` | where the agent runs Python |
| 2 | `llm_turn/` | everything the LLM touches: prompts, the toolsets, one turn |
| 3 | `agents/` | the **Agent** folder, the **Phase** contract, and one **Run**. It sits above `llm_turn/` because executing a Phase *is* `run_turn`, which is why there is no `run_agent` tool |
| 4 | `api/` | HTTP, grouped by what someone is trying to do: `mcp`, `chat`, `chat_management`, `onboarding`, `ide`, `dashboard`, `agents`. May reach anything; nothing may reach it |

`core.llm.build_model` and `core.events.emit` are what make the rule matter: nearly every package
needs them, so putting either in a feature package would make that feature a dependency of its
peers. `core/llm.py` is an external integration too and stays at tier 0 anyway — it is a builder
rather than a client, and every tier needs it. That exception is named here so nobody "fixes" it.

Three ways a feature is kept from crossing a tier:
- **What a lower tier can't look up, it takes as an argument.** `api/dashboard.controller` is
  *handed* a `Bound` and a `Catalog`; it never opens the deployment row. `editing.impact` is *handed*
  the saved queries it checks against, which is what keeps `modelstore` from knowing dashboards
  exist — `test_layering.FORBIDDEN` is the assertion, and it reads both spellings of an import
  because `from ...core import boards` is the spelling a check of module names alone misses.
- **A tool is agent vocabulary wherever the state it edits lives.** All toolsets are in
  `llm_turn/tools/`, importing the stores they write through, and all author their events through
  `tools/trace.py` (one `start`/`end` pair — a second spelling drifts from what the browser matches on).
- **`if TYPE_CHECKING:` is a cycle that hasn't failed yet**, not a fix. Move the thing down a tier
  or pass it in.

**Seven modules at the top of `modelstore/`, and one rule picks them:** the top level is what
asking a question needs (`client`, `catalog`, `schema`, `gate`, `shape`, `charts`) plus what both
subpackages share (`definitions`, because each parses the model's YAML). `modelgen/` builds the
model; `editing/` changes it by hand. Anything that fails that test has exactly one home, and the
imports say which — which is why `drafts` is in `editing/` and `evidence` in `modelgen/`.

**`modelstore/` is one package because the semantic deployment is one address.** `store_url` serves
the model *and* the queries; the store proxies Cube at `/refs/{ref}/…` and mints its JWT, so a
second client would be a second connection pool and a second error type for one service. The model
it carries bytes for is in the same package for the same reason: a client at one tier and the
model at another would describe two services where there is one.

Two things at tier 0 look like they belong elsewhere and do not. **`core/boards.py`** is the
dashboard rows: accessors over four tables `core.db.metadata` already declares, plus geometry that reads
nothing but `Tile`. They cannot go to `api/` however much a dashboard looks like a page — the agent
creates boards, adds tiles and saves layouts, and `llm_turn` sits below `web`. Same argument for
`core/transcript.py`: the event log *is* the transcript, and the agent authors it. **`core/deployenv.py`**
renders the compose hand-over for *both* services, so inside `modelstore/` the sandbox's deployment
file would be generated from within the model store's package.

**`api/onboarding/reachable.py` is in `api/` although it asks about both integrations.** It speaks HTTP itself
rather than borrowing either client, because it is asked about an address that is *not on the row
yet* and a service that may not exist. `controller.py` is its only caller and renders both answers
into one panel, so the two halves must classify a timeout, a refusal and a wrong service
*identically* — which is the pressure a split would work against.

`modelstore/editing/drafts.py` is not a client at all — it imports only `core`, and a module's home
is what it imports. It deliberately knows nothing about what a model file *may* be: that `cubes/<key>/*.yml` and
`views/<key>/*.yml` are the only legal paths is `workspace`'s rule, kept there so the agent and the routes
are refused in the same words.

## The subsystems

### Query time — `modelstore/`, `llm_turn/`
The agent answers questions about the one connected database and **never writes SQL**. It emits
Cube JSON queries that pass a four-tier gate:

| tier | what | cost |
|---|---|---|
| 1 | pydantic schema (`modelstore/schema.py`) | free |
| 2 | member existence, operator/type match, WHERE-vs-HAVING, granularity, scope (`modelstore/gate.py`) | free |
| 3 | `POST /refs/{ref}/sql` — Cube compiles to SQL, executes nothing | 1 HTTP call |
| 4 | `POST /refs/{ref}/query` — execute with row/time caps | warehouse |

Failures return as **text the agent can act on, never exceptions** — tier-2 rejections carry the
nearest matching member names. Tier 2 also refuses members from two warehouses (`definitions.warehouse_of`
reads the key off the name): Cube cannot join across data sources, so the refusal points at a
lookup or the sandbox instead. `gate.run` is all four tiers (what a chat turn wants); `check`/
`execute` split at the 3/4 seam for dashboard paths that need to know a query is sound *without*
running it. `execute` takes the `GateResult`, not the query, so the SQL/warnings survive instead of
being recompiled.

Cube is reached **through the model store**, at `/refs/{ref}/{query,sql,meta}` — the ref is the
route, and the store mints the JWT for it, so nothing on this side handles a Cube token.
`deployment.store_url` is the only address and `ModelStore.for_deployment` the only thing that
builds a session; `open_store` re-reads the row for callers too deep to be handed one. The
transport is **ref-parameterised** and `store.at(ref)` returns a `Bound` — a store and one ref —
which is what everything that queries takes, because a chat, a dashboard and a model being
compiled are each pinned to one ref for their whole life. **A chat, a board and an Agent each
name one ref, chosen when it is made** — the default is only what that choice starts on, copied
in by name (`core.refs.pinned`), so moving the default moves nothing already made. **What a chat makes is made on the chat's ref**: a board from a question chat, an Agent
from an agent chat, whose ref is its Agent's. An Agent's is
`ref:` in `agent.yml`, required, recorded on the Run when it begins. A chat and a board may
change theirs while empty and keep it once they hold anything. **Deleting a ref moves nothing**:
what was made on it keeps naming it, opens with a notice, and is the one case where a chat,
board or Agent holding work may choose another ref (`state.gone` is the test). Both writers of
`agent.yml` — the agent chat and the file route — write through `agents/definition.py`, which
refuses a changed `ref:` by that test (`revise.moved_ref`, with `ModelStore.gone` handed in), and the dashboard tools list, read and change only the chat's own ref's
boards, answering for any other as for one that is not there. An MCP
connection and a build may still name no ref, and there blank means the default. Startup pins
any blank chat, board or `agent.yml` to the default once (`refs.pin_blank`, `revise.pin_ref`).

**A chat answers across warehouses with a lookup** (`modelstore/lookup.py`, `run_query`'s
`filter_from`): a dimension column of an earlier result becomes an `equals` filter on a
dimension of the next query, its values read off the stored result so the model never retypes
them. `lookup.plan` refuses what would answer wrongly while looking right — a first result at
`max_rows`, more than `lookup_max_values` values, a measure, a time, two types. Across
warehouses nothing says the keys match, so the user is asked mid-step through the same queue
and card as a script (`trace.ask`, one question at a time on `Session.asking`), and the yes is
written on the step's `tool_end` (`lookup.confirmed`), where `matched_pairs` reads it back, so
a chat asks each pair once. The event carries the query as written and the lookup beside it,
never the values. A tile of a looked-up query is refused (`dashboards.looked_up`): it would
answer for every key. Chat only — a Phase has `extract` and MCP its own `run_query`, and neither
has anyone to ask.

Do not move the agent to writing SQL without deciding what happens to the gate: tier 2 can check
operators and granularities precisely *because* it inspects a `CubeQuery`, and none of that survives
parsing SQL. The expressiveness gap (`CubeQuery` is `extra="forbid"`, no `ungrouped`, so a ratio or
period-delta can't be expressed) is closed downstream — post-processing rows in the **sandbox**,
not by widening the gate.

### Model generation — `modelstore/modelgen/`
Builds the Cube data model a source exposes. `modelgen` and not `model` because "model" is also the
LLM. Four stages, three step rows: `read` → `cubes` → `describe` → `views`, each runnable and
re-runnable alone. `read` caches a catalog rather than writing model files, so it records no step
row; `cubes` runs it if nothing is cached. There is deliberately **no `connect` step** — connecting
is a form, a step records that something *ran*.

Three invariants: **the LLM returns decisions, never YAML** (pydantic objects via
`with_structured_output`, checked against a derived menu); **Cube is the validator** — a candidate
model goes to the real Cube and it says what's wrong, so do not write a YAML checker; **nothing
survives only in memory** — steps run minutes or days apart, each writes what the next needs onto
the `deployment` row.

**`steps.action` is the only way to run a stage** (a caller chooses which and in what order, never
how), and it targets one ref, resolved once (blank means the default). **`publish.install` is the
only way a build reaches Cube — non-destructively**: it is `editing.refs.deploy` with
`publish.check` as the check, so the model is stored whole on a fresh `check-<hex>` ref, checked
there, and deployed to the target ref only if it compiles. One Cube compiles every ref independently, so a model Cube
refuses stays readable at its check ref (`GET /api/ide/refs/{ref}/rejected`) and nothing serving
moves until it compiles. Throwaway refs (`check-…`, `probe-…`) are random, matched by
`client.THROWAWAY`, hidden from every route by `client.hidden`, and swept at job start
(`workspace.sweep`), which keeps the newest check ref.

**What changed in a warehouse is `modelgen/drift.py`**, two pure functions over a ref's files and
the cached read: `compare` lists new and missing tables and columns, reading each cube's
`sql_table` and `{CUBE}.` references off its YAML so a hand-extended cube is compared as it is,
and `additions` returns the files that add what is new — a new cube as `build.cube` emits it, a
new column appended round-trip. They land in the ref's **draft**, never a deploy, because adding
is an edit and the editor is where an edit is reviewed. What disappeared is reported, never
removed: cubes are append-only, and what replaces a dropped column is a judgment. A re-read must
not be answered from Cube's result cache, which is keyed on the SQL, so each probe carries a
predicate naming its own ref (the store's REST door refuses `renewQuery`).

### Editing on a ref — `modelstore/editing/`, `llm_turn/tools/editor.py`, `api/ide/`
Changing a model by hand on a ref, and deploying it. Read "Why refs are whole" in `docs/architecture/data-model.md` before adding anything
that relates two refs: **refs are peers, deployed whole**. A ref is created as a copy of another and
nothing relates them afterwards — no branch, no merge, no history. `main` is edited and deployed like
any other ref and is the one that cannot be deleted. The **default ref** (`core.refs.default()`,
on the deployment row) is what a chat, a dashboard, a Run and a build use when they name none;
`ModelStore.resolve("")` is the only way to read it, and falls back to main when it names a ref
the store no longer has. Rows in the `refs` table carry a label and where a ref was copied from;
a store ref with no row is shown under its own name.

**A ref being edited has a draft on this machine, and the draft is the current model.**
`editing/drafts.py` holds two trees per ref — `origin/` as the store had it at the revision the
draft was opened from, `model/` as it is being edited — plus `origin.json` carrying that `rev`.
That is what makes "what have I changed" and "put it back" answerable without asking the store,
and what makes staleness a `rev` comparison rather than a guess. A draft is a working copy, never
a second source of truth.

`workspace.py` is the one door for the HTTP routes and the editor tools, with three
non-interchangeable entry points: `stage` (tiers 1-2, writes nothing), `validate` (tiers 1-3
plus what it newly breaks in saved queries, on a throwaway ref it then deletes) and `deploy` (the
same, then the whole draft stored). `stage`'s `write`/`delete` are an *overlay* on the draft, not
a change set: the only caller passing them is the agent gating a proposal it has not written
anywhere. `workspace.ensure` checks a ref out on first touch, so every entry point is
self-healing.

**`editing.refs.deploy` is the only way a ref changes**, for the editor and a build alike: store the
model to a fresh `check-<hex>` with `if_rev=0`; check it there; compare saved queries against what
was already broken; under the ref's lock, store it on the ref with `if_rev`; delete the check ref
(a build keeps a rejected one). The store answers 409 for an `if_rev` that is no longer current,
and that is someone else's deploy — the draft is kept and marked stale, never overwritten. The
lock is a process-wide `asyncio.Lock` per ref: a route that finds it held answers `RefBusy`
(409, "busy"), a build waits for it. A draft write takes the same lock, so a deploy never reads a
draft that is half written.

Everything is **set-shaped**: a change spanning two files can't compile one at a time, so a
verdict covers the whole draft and one request stores it. Cubes are **append-only** (add/edit
descriptions, never rename or remove); views are freely rewritable. Failures are an
`Outcome`/`Verdict`, never an exception. An unchanged body makes no new revision, so a deploy that
changed nothing is not a write.

**Grounding is part of the ref** (`modelstore/grounding.py`). `grounding/<rules|skills|
certified_queries>/<name>.md` is saved and deployed with the YAML, whole — `workspace.deployable`
is the one rule for what a deploy stores, while `edits.check` and Cube are given `model_yaml`
alone. Every agent reads it from its own ref when a turn starts: always-rules after the static
prompt, the rest through `load_grounding`, certified queries beside `search_model`'s answer —
in a chat, in every Phase whatever its Bundles, and over MCP through `describe_model`. **It warns
and never refuses**: `Grounding.problems()` and the certified queries the new model cannot answer
(`refs.Landed.flagged`) are warnings at stage, validate and deploy, so `validate_model` is where
the editor agent learns of them. A selection of warehouses copies all of it: it belongs to the
ref, not to a warehouse.

The client's file and catalog caches are **process-wide**, keyed by store and ref, and cleared by
`put_model` and `delete_ref`, so a deploy through one session is never followed by another reading
the old model. Deleting a ref deletes its editor chats and their checkpoints; its other chats, boards and
Agents keep naming it and ask for another ref when next opened. It is refused for main, the
default, and a ref a build is writing.

### Dashboards — `core/boards.py`, `modelstore/charts.py`, `api/dashboard/`
The same machinery pointed at a repeated question. A tile stores the **query, not the rows**. Read
`api/dashboard/__init__.py` before touching this; its three invariants: **the row is the truth and a
tool event carries only intent** (undo comes from `layouts` being append-only, not from state on the
event); **a refresh is atomic** (every tile compiles before any executes, and the same pass runs on
open); **a refresh re-executes, never rewrites** (whether a window moves is a property of the stored
query — Cube resolves `"last 30 days"` at execution time). **The agent authors and arranges; the
page runs** — refresh is a button, because an agent that could trigger one turns "tidy up this
board" into a dozen warehouse queries. A just-added tile has no data until someone refreshes, and the
prompt says so. `charts.CHART_TYPES` is exactly what `ResultChart` draws — widen the renderer branch
*before* the tuple. It sits in `modelstore/` beside the renderer limits it has to agree with,
because "does this chart fit these columns" is a question about a query and never about a row.

### Code execution — `sandbox/` (client), `llm_turn/tools/code.py`
A Python sandbox on the *query* agent, not an agent of its own. Read `sandbox/__init__.py` first.
**What keeps the gate load-bearing is that the sandbox holds no credential** — `run_query` and the
interpreter are in the same hands, safe because the sandbox can't sign a Cube token and has no
warehouse password. `export_result` (a chat) and `extract` (a Phase) are the only ways rows cross
over. This buys the arithmetic a `CubeQuery` can't express (ratios, period deltas, shares).
The sandbox can reach the network — the portal runs nothing, so it cannot run the sandbox with
`--network none`, and that is the accepted price. A script is shown before it runs
(`approve_scripts`); the approval carries the script body and is the one event with a body. Stopping
asks the service to kill the process *group*; it does not cancel the stream.

### Agents — `agents/`, `api/agents/`
A sequential pipeline someone repeats, defined by a folder rather than by code, following
*Interpretable Context Methodology* (arXiv:2603.16021). Read "The folder is the state" in `docs/architecture/agent-engine.md` before proposing a
table for any of it: **the folder is the definition**, there is no row and no builder behind it,
and the numbering of `phases/NN_name/` *is* the execution order — so inserting a step is renaming
folders, which `agents/structure.py` does along with every file that names one. The root is the directory `praxis` was launched from, `AGENTS_DIR` overrides it, and it
is deliberately not `DATA_DIR`: an Agent beside the code is an Agent in git, which is the only way
the prose that decides a model's behaviour becomes diffable.

Two files at every level and the same split at both: `.yml` is what the machine reads, `.md` is
what the model reads. Every Phase is one `run_turn` with a scoped prompt and the tool **Bundles**
it asked for, plus `write_output`, which no Bundle contains — every Phase is the same kind, and a fixed
computation is a prepared script the turn runs. A **Reference** input is inlined into
the prompt verbatim; a **Working** input arrives as prose or as a `Profile` shape with the bytes
in the sandbox. That is the whole of the layer distinction, and it is expressed as two path roots
— Reference resolves against the Agent, Working against the Run.

**A Run pauses in two structurally different places**, and conflating them is the mistake this
section exists to prevent. A **Gate** is between Phases, recorded in `run.json`, and survives a
restart. An **approval** is mid-Phase on an in-memory queue and cannot; a restart while a script
waits fails that Phase. Everything that goes wrong **fails the Phase** rather than continuing — a
spent model-call limit, an unanswered approval, a declared output that never appeared. This is why
a Phase does not run under the chat's `exit_behavior="end"`: an unattended Run that writes a
confident artifact from half the work is worse than one that stops.

**A Phase's `query` Bundle is not the chat's.** `run_query` answers a person — rows in the reply,
a table in the transcript, capped at `max_rows`. A Phase answers the next Phase, so it gets
`extract` instead: `gate.check`, then `gate.pages` reading 50,000-row pages (Cube's per-request
maximum) straight into a CSV in the Phase's `output/`, up to `agent_max_rows`, past which it writes
nothing rather than a file that looks finished. The model gets the file's `Profile` and never the
rows, and the event carries no `preview`, so no rows reach the Run's log either. Offset paging is
safe because there is no `ungrouped`: every row has a unique set of dimension values, and `pages`
appends them all to the order. The `python` Bundle is `run_python` alone — an extract is already
in the sandbox, and `export_result` exists to move a chat's stored rows there.

`run_turn` takes its sink so a Run's events land in `runs/<id>/events.jsonl` — one seam, two
sinks, never a second copy of the loop. Declared outputs land in `output/` and everything else
the script wrote lands in `scratch/`, because only `output/` is visible to the next Phase while a
chart nobody declared is still worth keeping.

One Run per Agent, held by a lock file in the Agent's folder — **never `core.jobs`**, whose lock is
machine-wide and would let a twelve-minute Run block a model rebuild. There is no scheduler, and
adding one would undercut the Gate the rest of this rests on.

**Prepared work is written with the Agent, so a Run does not re-derive it.** A Phase may
list `queries:` (`phases/NN/queries/<name>.json`, each writing `<name>.csv`) and `scripts:` (`.py`
beside `phase.yml`). The Phase's prompt inlines them and the agent runs them with
`extract_prepared` / `run_prepared`; it writes its own only when the Brief or the data needs it,
and the Run page flags a step that was not the prepared one. An unchanged prepared script runs
without approval — it was reviewed when it was saved — and that is
matched on the whole text (`Session.prepared`), so any edit asks again. The agent chat writes them
at creation with `search_model` and `check_query`, which compile a query without running it and
return the CSV header `extract` will write; that header is what lets a script be written against
real column names. `contract.load` checks a query's shape only; `validate_agent` checks its members
against the served model. A script cannot be checked until a Run executes it.

A declared `.csv`/`.tsv` holding only a header **fails its Phase** — an agent that could not find
its data writes exactly that, and the next Phase cannot tell it from a finished file. `may_be_empty` in `phase.yml`
names the outputs for which no rows is a correct answer, so the exception is written where the
output is declared.

On screen, an Agent is two tabs over one **Canvas** (`AgentCanvas.tsx`, `@xyflow/react`, lazy):
**Build** edits it and **Run** draws one Run over it read-only. **The canvas is a view, never a
store**: `api/agents/canvas.graph` turns `contract.load`'s answer into blocks and
connectors, positions are computed from folder order on every render, and anything the browser
might decide for itself — which block may feed which (`feeds`), whether a connector is refused
(`problem`), whether the order may change (`held`) — is shipped from the server, asked of the same
rule `load` refuses with. The canvas edits only by gesture — a drawn connector, a dragged block,
**+** — and everything else is asked of the agent chat, which writes whole files; the block card
shows and does not edit, so a setting has one place it changes rather than two that can disagree.
Every canvas edit is a request about files:

- `agents/definition.py` is the only module that writes a definition file, for the agent chat's
  tools and the HTTP routes alike: making an Agent, reading, writing and deleting its files. Every
  refusal is asked there once and comes back as a `Refusal` whose kind a route turns into a
  status, so the two doors cannot drift. What it cannot look up, whether a ref is gone, it is
  handed.
- `agents/revise.py` appends a drawn connector's inputs to one `phase.yml`, round-trip with
  `ruamel.yaml` so a person's comments survive, re-validated against `PhaseSpec` before anything
  is written. Its refusal of its own is connecting a file the source does not declare.
- `agents/structure.py` inserts and moves a Phase. `propose` is the confirm sheet and
  `apply` proposes again under the runner's lock, so the sheet cannot show one plan while another
  lands. A rename rewrites the folder name as a whole word in every text file of the definition,
  prose included, because a `CONTEXT.md` naming `02_x/output/…` is an instruction the model
  follows. Refused while a Run is running or paused: `state.begin` fixed its Phase list by folder
  name, and `runner.advance` would find the renamed folder gone and call the Run done.

The block card is `AgentInspector`, over the canvas so the docked chat stays in view; it edits
nothing but which files a drawn connector carries. **Files** beside the canvas reuses `CodeEditor` — but **not `FileTree`**, which is
hardcoded to `cubes/`/`views/` and means the model. `AgentFiles` groups by
phase instead, because a Phase is the unit someone thinks in and the folder *is* the meaning, the
same argument `FileTree` makes for its two groups.

Tests cover the deterministic half: contract parsing and each of its refusals, path-root
resolution, which checks belong to write time versus run time, `run.json`'s transitions including
**Stale**, `layout.writable`'s line between a definition and a record, which artifact a Gate
permits, the canvas's graph agreeing with `load`, every `revise` refusal and that comments survive,
and every `structure` rename, rewrite and refusal. A real Run needs both services and a model, so it is verified by running one.

### Web portal — `api/`, `src/web/`, `core/transcript.py`, `core/events.py`
`praxis` opens a browser Jupyter-style. **One flat event stream is the contract** between agent and
browser. Two invariants: **the event log is the transcript** — `Session` provenance is rebuilt from
it (`llm_turn.session.replay`), so nothing lives only in memory; and **tools author their own events**
via `llm_turn/tools/trace.py`, so a gate rejection reaches the browser with its reasons. The one
exception is `output` (a running script's stdout, live-only — the whole of it lands trimmed on
`tool_end`); check a type is already stored elsewhere before adding another wire-only one. **All
three agents share every seam**: `run_turn`, `api.streamTurn`, `events.applyEvent`,
`Transcript.tsx`, `Approval.tsx`, and `ChatPanel.tsx` with its `useTurn` — a second copy drifts and
drops something. A chat differs only in what it is handed: where a turn streams, the suggestions,
whether files attach. Only Chat keeps history; the model's and an agent's chats start empty on
every visit and make their chat on the first message.
A Run shares `run_turn`, `api.streamTurn` and `Approval` and needed two parameters rather than a
fork: `run_turn` takes its sink and its checkpointer thread, and `Approval` takes where the answer
goes. It does **not** share `Transcript`: a Run answers in its files, and a transcript of a
model's turn is the wrong shape for reviewing one. `RunStory.tsx` renders it phase by phase, and
the Run tab's canvas shows one phase at a time with the same `RunHead` and `PhaseSection` — a Run
whose Phase list no longer matches the folders is shown only as the story. Each phase shows
the plan (`controller._plan`, lifted from each Phase's `phase.yml` and the first heading and
paragraph of its `CONTEXT.md`), what it did as plain sentences, and each output's head with every
row counted (`/runs/{id}/preview/…`). It reads `run.json` and `events.jsonl` every two seconds
while a Run streams — the runner files each event under its Phase's name — and takes from the
stream only the approval, which is stored nowhere.

**Rows are not in the trace.** `tool_end` holds `rows[:MAX_POINTS]` plus a `result_id`; the full set
is its own transcript block from the `results` table. Header and chart are pure functions of (query,
catalog, rows) in `modelstore/shape.py` / `modelstore/charts.py` — derived, never asked for; `chart_for`
returning `None` (no chart) is a normal, correct answer.

**The HTTP surface is six prefixes on the wire**, one per thing someone is trying to do, each served
by a package under `api/`:
`/api/onboarding` (connect → hand over → build), `/api/ide` (the model and its refs),
`/api/chats` (a chat in use), `/api/dashboard`, `/api/agents` (an **Agent**, its **Runs**, and the
chat that authors it), `/api/mcp`. A seventh prefix is a claim there is a seventh thing someone is
trying to do.

`agents` carries its own chat routes rather than sharing `/api/chats`, on the `ide` precedent —
and the agent chat's scope is `agents/<agent>/chat.json`, not a column on `chats`, because
everything about an Agent is its folder.

Two things do not get a prefix of their own, for reasons worth keeping. `chat_management`
shares `/api/chats` with `chat` — making and naming a chat is a different product surface from
using one, but it is the same noun, and nothing in it goes deeper than `/{chat_id}` so neither can
shadow the other. And a result stays at `/api/results/{id}`: it belongs to a chat, but the browser
addresses it by id alone from a `tool_end` event, so it is a permalink rather than a sub-resource.

`onboarding` runs two routers because `POST /pipeline/{key}/{stage}` is as broad as two path
parameters get — under a shared `/api/onboarding` prefix it would have answered for
`/warehouses/{key}`. **"Catalog" appears nowhere** — the name means `modelstore.catalog.Catalog`
(the served model), and a warehouse's tables are `/api/onboarding/warehouses/{key}/tables`.

The browser is separate products, so separate modes, read off the hash and nowhere else. The
rail (`Rail.tsx`) splits them by how often they are visited: **work** — chat / boards / agents —
is what someone does with their data every day, and **Setup** (`#setup/<section>`, `SetupNav.tsx`)
is everything about connecting and shaping it — Warehouses, Model, Assistant (the language model
and the limits), Access (the page that hands these tools out over MCP), Deployment — visited when
something changes. Setup's sections are a list
beside the page, as Chat's chats are, and what one of them owes (`SetupNav.owed`) is the one rule
behind both its own dot and the rail's. The first-run wizard is `Onboarding.tsx`, which owns the
whole screen until every step `GET /api/onboarding/setup` lists is done — the language model first,
then a warehouse, both deployments and a built model; it is not Setup. Which steps are done is
`onboarding.controller.setup_steps`, shipped, read off what is true now, so a cleared key reopens
the first. The wizard's first step and Setup › Assistant are one `ProviderForm`, drawn from
`preferences.FORMS` as the server ships it. Agents has two tabs over one Agent,
because authoring it is an unbounded editing session and running it is a stateful object with
consequential buttons — the same argument the rail makes about work versus setup.

## The deployment — the portal runs nothing

The portal holds warehouse settings, mints secrets, renders a compose file per service, and is told where
things are. It starts nothing — not Cube, the store, the sandbox, or a probe — so it can never
observe a stop. **Two deployments, sharing nothing:**

- **The semantic layer** — `modelstore`, `cube-api`, `cubestore`, all published images. **Cube's
  port is not published**; the store serves it at `/refs/{ref}/query`, minting a JWT that names a
  ref *and* a revision. One authenticated door; `CUBEJS_API_SECRET` never leaves that compose file.
  Cube runs its **stock** image with `cube.py` supplied through compose `configs`, so there is no
  image of ours to build. `CUBEJS_DEV_MODE` is false and one Cube serves everything: dev mode
  disables JWT verification, and upstream runs it only for warehouse introspection and pre-agg
  building — this portal reads the warehouse through the production Cube and builds no
  pre-aggregations.
- **The sandbox** — where the agent runs Python. Optional to the code, required by onboarding.
  Its own published image, sharing nothing with the semantic layer: no network, no volume, no
  secret. `SANDBOX_EXEC_TIMEOUT_S` and `SANDBOX_PROFILE_TIMEOUT_S` are rendered into its file
  rather than left at the image's defaults, so `sandbox.client`'s caps can be held above them
  from this side — `test_timeouts` is what holds both pairs in order.

**Each file names its compose project after the deployment** (`deployenv.deployment_id`, a hash
of the API secret): compose keys a stack and its volumes on that name alone, so a fixed one let a
second install's `up -d` take over the first one's containers. It must stay derived from
something minted once per row — a name that changed between downloads would start an empty
stack beside the running one.

**One deployment, one row** in `deployment` (`id = 1` is a CHECK), holding addresses and
secrets only; each **Warehouse** is a row of `warehouses` (`core/warehouses.py`), keyed by its
**Key**, holding its settings, steps, cached tables and last check. The semantic hand-over
declares every warehouse as a Cube data source — `CUBEJS_DATASOURCES` plus decorated
`CUBEJS_DS_<KEY>_*` settings, and an undecorated, type-only `default` because Cube requires one.
A changed warehouse is **Pending** (`deployment.state.pending_apply`) until a check through the
running Cube passes. `core/deployenv.py` is the
one place that decides what a deployment needs and **generates** the hand-over — no `.env`, nothing
to disk. The templates are inlined there (`SEMANTIC`/`SANDBOX`) because `uv_build` ships only
`src/praxis` and a wheel must be able to render a hand-over. `SEMANTIC` is the only
copy here, with the store's own `compose.yml` as its reference — they can drift, accepted
deliberately, and `MODELSTORE_IMAGE` is the line to move when the store is upgraded. Pinning is
the only compatibility control there is: **the store reports no contract**, so `CONTRACT` is the
sandbox's alone and `reachable.semantic` checks none.
`GET /api/onboarding/deployment/{service}/compose` is the only route that returns secret *values* (that is
its whole purpose) and answers `Content-Disposition: attachment`.

**A warehouse's secrets are never stored.** `warehouses.SECRET` is the one rule for which
settings are secret (a name holding PASS, SECRET, TOKEN, CREDENTIALS or PRIVATE_KEY);
`warehouses.split` takes them off what was typed before anything is written, so the row keeps
`settings` (values) and `secrets` (names only). A typed value is written once, into that
request's `handover`: the whole compose file for the first warehouse, and for a later one or an
edit the lines to change in the file already running. Every other rendering — the compose route,
`compose_lines` — writes each secret as `""  # fill in`. The browser holds a `handover` in memory
for the life of the page (`deployment.remember`) and nowhere else. Do not add a way to read a
secret back: there is nothing to read, and that is the point.

Connecting is **two steps** because the portal can't do the middle one: `POST /warehouses` stores
a warehouse and, the first time, mints secrets with no addresses → someone runs the compose file
→ `PUT /deployment`
receives `store_url` and `sandbox_url` and checks each before storing. Four conditions, and
conflating them is the mistake the glossary exists to prevent: `deployed` (an address is stored) →
`onboarded` (both are, plus a model) → *reachable* (something answers and it's the right thing) →
*serving* (Cube is compiling a model). Only the first two are properties of the row; the other two
cost a request. `api/onboarding/reachable.py` holds both reachability questions.

## Storage — one file, one schema

`core.db.metadata` is every table this process creates and `~/.praxis/praxis.db` holds all of them:
`chats`/`events` (the transcript), `results`, the dashboard tables, `deployment`, `warehouses`,
`refs`, `mcp`, `providers`/`preferences` (Setup › Assistant), and LangGraph's `checkpoints`/`writes`. `core.db.connect` is the one opener, so `PRAGMA foreign_keys` can't drift.
**The accessors live beside the schema**, one module per group: `deployment.py`, `warehouses.py`,
`refs.py`, `access.py`, `transcript.py`, `boards.py`, `preferences.py`. That is the rule that keeps `core` from being a junk drawer despite its size — a module
belongs here when it needs nothing from above, and a table's accessors never do.
The file is **chmod 600** (`db.create_tables` sets it) because the `deployment` row holds the
secrets the hand-over is minted with and `providers` the language-model keys; no warehouse
password is in it. `DATA_DIR` scopes the whole install, warehouses
included — a scratch dir is a scratch everything.

**The file carries `core.db.SCHEMA_VERSION`** in `PRAGMA user_version`. A file with tables and
another version is refused, by the launcher before uvicorn starts and by `create_tables`, with
the steps to start fresh. Bump it whenever a column changes: `create_all` adds a new table but
never a new column, so the failure is a message at startup rather than a missing column at the
first query.

**A file is not a row.** An uploaded CSV, a script's chart and a file's profile live in the
**sandbox service's** volume, one directory per chat, with no table — a row would only ever be a
stale copy of `ls`.

**Everything about an Agent is the same argument, made deliberately** — its definition, its Runs,
each Run's event log and artifacts, and the record of where a Run is paused are all files under
`agents/`, and `core.db.metadata` gains nothing. The one thing given up: an
approval pause cannot be written down, so a restart mid-Phase costs that Phase.

## Conventions

- **Tiers before packages.** A module's home is what it imports, not what it's about. `test_layering`
  will not let it import upward, and `FORBIDDEN` there covers the one edge a tier is too coarse to
  express: `modelstore` may not name `core.boards`.
- **A name is taken once.** `modelstore/` holds `gate.check`, `edits.check`, `impact.check` and
  `publish.check`. All four are qualified at every call site and none is ambiguous in context, but a
  fifth `check` in that package should be refused. `label_of` is a column header; the deployment's
  name is `Deployment.label`.
- **`catalog` is the served model and nothing else.** The warehouse's tables are an
  `Introspection`: `modelgen.read.introspect` produces one, `steps.cached_introspection` decodes
  the cached one, and the deployment row carries it under `introspection`. `catalog` sits beside
  `schema`, and the two are easy to confuse.
- **A name is taken once.** `Catalog`/`Entity`/`MemberDoc`/`Folder` mean the *served* model
  (`modelstore.catalog`); the generation side is `Introspection`/`Definition`/`MemberDescription`/
  `FolderDecision`. Grep before naming.
- **`agents/` points at two sizes of thing, and both are correct.** `agents/` in the launch directory
  is the *content* — the Agent folders someone authors and commits. `praxis.agents` is the
  *engine* that reads them. The same shape as `modelstore` beside `semantic`, and documented here
  rather than renamed: renaming either would move the name off the thing the domain word means.
- **One rule, one place.** What re-running a step discards, what a failed step looks like, layout
  validation — each lives once and is shipped to the browser, never recomputed there.
- **No single-caller private helpers** — inline them; procedural flow reads better than one-use hops.
- **One `try` per function** where practical — one `try` at the top, `except` clauses at the end.
- Tests cover the deterministic half only. Anything container- or LLM-dependent is verified by
  running it against a live source, not mocked.
- Comments explain *why*, especially where a Cube behaviour forced the design. Describe only the
  code as it is: what was removed and why belongs in the commit message, never in code, comments
  or docs.
- Ruff, line length 100, `select = ["E", "F", "I", "UP", "B"]`.

## Cube behaviours that forced the design

None of these is guessable from Cube's docs:

- **Cube compiles every `*.yml` anywhere under the model mount**, not just `cubes/`/`views/`. One
  stray YAML file elsewhere in the model takes it to zero cubes, so a path outside those two
  directories is refused rather than written. Markdown is never read, which is what lets
  `grounding/` live in the same snapshot; the store (from 0.3.0) accepts `.md` only there.
- **A model change is live within seconds, with no restart.** `cube.py` keys Cube's compiled-model
  cache on `<ref>@<rev>` and reads that revision's immutable snapshot, and the store mints the JWT
  carrying both — so a new revision is a cache miss and a recompile. This is *why* the edit gate
  runs before the write: there is no restart afterward to hide behind.
- **Cube qualifies a single-identifier `sql:` but passes an expression through verbatim** — so
  `sql: quantity * unit_price` dies with an ambiguous-column error once a join is involved.
  `decide.qualify_expression` qualifies multi-column expressions with `{CUBE}`.
- **`CUBEJS_DEV_MODE=true` disables JWT verification** and is what serves `/playground/db-schema` —
  so nothing reads that endpoint; catalog reads come from `information_schema` instead, which works
  against a production-mode Cube on someone else's machine.
- **Production Cube refuses to query without Cube Store** (`/v1/meta` answers, every `/v1/load`
  fails), which is why the compose file ships three services.
- **Cube Store publishes one architecture per tag, with no multi-arch manifest** — `latest` is
  amd64, `arm64v8` is arm64, and the wrong one fails at `up` with "no matching manifest" instead
  of falling back. `deployenv.CUBESTORE_IMAGE` picks it from the portal's own `platform.machine()`,
  which is wrong when the services run on another architecture; the rendered file's comment says
  which line to change.
- **A grouped time dimension comes back under two keys** (`sales.invoiced_at` and
  `…invoiced_at.month`), so a result header is computed by `shape.columns_of`, never
  `Object.keys(rows[0])`.
- **`httpx` transport errors do not subclass `OSError`.** The established catch pair is
  `(StoreError, httpx.RequestError)`; grep for an existing except-clause before writing one.
  `StoreError.where` says which half of the one address failed — `store` or `cube`.
- **A stored `dateRange` is not a window** — Cube resolves it at execution time, so `"last 30 days"`
  moves and `["2026-01-01","2026-01-31"]` does not, and nothing in the stored query distinguishes
  them until `LoadResult.resolved_ranges` reads what Cube echoed back.

## LLM / infra gotchas

- **Reasoning summaries need Azure `AZURE_OPENAI_API_VERSION=2025-03-01-preview` or later**;
  nothing checks it, so an older version answers without them. `REASONING_SUMMARY=detailed` is what actually fills the panel
  (`"auto"` frequently emits nothing).
- **The Responses API makes `.content` a list of blocks, not a str.** Never read it directly —
  `core/llm.py` (`text_of`, `reasoning_of`) is the only correct accessor, and it takes the
  message: Ollama and LiteLLM put reasoning in `additional_kwargs`, not in the content.
- **A provider is one row of `core.llm.PROVIDERS` and one form in `core.preferences.FORMS`**, and
  its kwargs are pure functions of its resolved fields and the `Preferences`, which is why
  `test_llm` can build every class with no network. No proxy: a service
  in front of the model would be one more thing the portal does not run. LiteLLM is a row, not
  the route, because its chat-completions shape drops the Responses API's reasoning summaries.
- **A thread is pinned to the provider that wrote it.** Its history holds that provider's own
  blocks (Responses API reasoning ids, signed thinking) and another refuses them, so `run_turn`
  compares `response_metadata["model_provider"]` on the last answer with `llm.provider_of` and
  acts on `ON_PROVIDER_CHANGE`. That tag is per package, not per prefix — Azure writes `openai`.
- **Structured output is `method="json_schema"` at every call.** It is the default everywhere
  except Anthropic, whose default forces a tool call, and thinking refuses a forced tool.
- **What the portal chooses is stored, not read from `.env`.** `Settings` holds four startup
  settings (`DATA_DIR`, `WEB_HOST`, `WEB_PORT`, `AGENTS_DIR`) and, for everything else, an
  optional override: `preferences.current()` and `preferences.options()` resolve default → stored
  → environment on every read, and `preferences.locked()` is what Setup shows read-only. Read a
  preference through `preferences.current()`, never `settings` — the setting is None unless
  overridden. Tests start with every override unset (`conftest.no_overrides`), so a developer's
  `.env` decides nothing.
- **`pydantic-settings` reads `.env` into `Settings` and puts nothing in `os.environ`**, so SDKs
  looking up their own env vars find nothing; `build_model` passes `api_key` explicitly. Keys
  are `Field(repr=False)`, so a traceback printing `Settings` prints no secret.
- **`get_stream_writer()` raises outside a runnable context** (how unit tests invoke a tool
  directly); `core.events.emit` swallows exactly that `RuntimeError` into a no-op.
- **Event-assertion tests monkeypatch `emit`**, so the real no-op path and serialization bugs
  (`asdict` on a pydantic `ChartSpec`) go uncovered — `test_query_tools.py` / `test_code_tools.py`
  drive tools with `emit` left alone for that reason. When a fixture replaces the thing under test,
  add one case without it.
- **`python-multipart` is a separate dependency**; without it `UploadFile` fails at *request* time,
  not import — the upload route looks fine until the first file.
- **Compose interpolates `$` *after* the YAML is parsed**, so every setting value in the
  hand-over is written JSON-quoted with `$` doubled (`deployenv.warehouse_lines`). Unquoted, a
  certificate is not a scalar at all; un-doubled, a value containing `$` arrives truncated. This
  is also why `render`'s unresolved-variable guard skips the warehouses block.
- **A warehouse's settings are not all `CUBEJS_DB_*`** — Athena's are `CUBEJS_AWS_*`, which is why
  `controller.ENV_PREFIXES` is a tuple. Which settings each warehouse needs lives twice, on
  purpose: `deployenv.REQUIRED` refuses, and `WarehouseForm.tsx`'s table draws the form.
