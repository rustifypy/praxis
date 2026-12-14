# Contributing

Thanks for considering it. This project follows the standard GitHub flow: fork, branch,
PR against `main`. Everyone participating is expected to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Contribution flow

1. Fork the repo and clone your fork.
2. Create a branch off `main`: `git checkout -b fix/short-description`.
3. Make your change. Keep it scoped — a bug fix doesn't need surrounding cleanup, and a
   PR that mixes an unrelated refactor with the fix is harder to review and harder to
   revert.
4. Run the loop below (`make test`, `make lint`) and, for anything container- or
   model-dependent, verify it against a real source (see below) — the test suite can't.
5. Open a PR against `main` on this repo. The template asks what changed, how you
   verified it, and whether docs need updating; fill it in rather than deleting it.
6. CI runs `make lint` and `make test` on every PR. A maintainer reviews from there.

Small, focused PRs get reviewed faster than large ones. If you're planning something
bigger than a bug fix, open an issue first so the approach can be discussed before you've
written the code — especially for anything touching an invariant documented in
`AGENTS.md`.

## Setup

```bash
cp .env.example .env      # set QUERY_MODEL and its provider's key
make install              # uv sync --all-groups --all-extras
```

You need a warehouse of your own — nothing is bundled. `make web` opens the portal, and the first
run walks you through connecting one; later ones are added under **Setup → Warehouses**.

Connecting writes a row to `~/.praxis/praxis.db` (chmod 600) holding the warehouse's settings
and the names of its secrets — never their values — and **starts nothing**. The portal does not
run Cube or the sandbox. It renders a compose file per service; you run `docker compose up -d`
wherever they should live, and paste the two addresses back. Connecting is two steps because the
portal cannot do the middle one.

`api/onboarding/` is the only writer of those rows and the only caller of `steps.action`. Keep it
that way: a second surface would write the form's validation and the pipeline's confirmations
twice, which is how two implementations of one rule start disagreeing.

A warehouse running on your machine is `host.docker.internal` from inside the containers, not
`localhost`. The Cube Store image is picked from the portal's own architecture; if the services
run on another one, the compose file's header comment says which line to change.

## The loop

```bash
make test                 # deterministic tests: no containers, no model calls
make lint                 # ruff check + format --check
make fmt                  # fix what is fixable
```

Run `make lint` before opening a PR; CI runs the same commands.

Anything that talks to a container or the model is **not** covered by the test suite.
Verify that by running it and checking the result:

```bash
make web                     # build a model on a real warehouse, then ask
```

and compare the answer against the database directly. The chat's tool calls show the Cube
query and the SQL it compiled to. Several real bugs in this
repository were caught that way and would not have been caught by a mock.

**Re-running the `cubes` step discards the views and descriptions**, and those cost one model
call per table to rebuild, so the picker warns first. A build is checked on a throwaway ref and
deployed only if it compiles, so a failed rebuild leaves the serving model as it was.

## Code style

Ruff, line length 100. Beyond that, two habits this codebase holds to:

**Inline single-caller helpers.** A private function with one call site is a hop the
reader has to follow for no benefit. The pipeline in `modelstore/modelgen/` is procedural on
purpose — it reads top to bottom. Helpers earn their place at two or more callers, and
especially when they exist so two code paths cannot drift apart.

**One rule, one place.** If a rule is written twice it will drift, and the review that
caught four of these found each copy already meant something slightly different. What a
valid warehouse is, what re-running a step discards, what a failed step record looks
like — each has exactly one implementation, and the browser is
shipped the answer rather than recomputing it.

**Say why, not what.** Most comments here record a Cube behaviour that forced a decision:
why joins are dropped without a primary key, why expressions are `{CUBE}`-qualified but
bare columns are not, why a build is checked on a throwaway ref. Those are the comments worth
writing.

## Adding a warehouse

Two independent pieces, and you can do the first without the second.

**Connecting** — the form takes `CUBEJS_DB_*` (and Athena's `CUBEJS_AWS_*`) settings, and
`POST /api/onboarding/warehouses` checks every name carries one of those prefixes
(`controller.ENV_PREFIXES`). Which settings each type needs lives in two places on purpose:
`deployenv.REQUIRED` refuses a warehouse missing one, and `WAREHOUSES` in `WarehouseForm.tsx` draws
the form. A type in neither still connects with whatever settings are typed in.

A warehouse needing a different Cube build is a `deployenv` change: Databricks is in
`JDK_DRIVERS`, so the hand-over renders `cubejs/cube:<version>-jdk` with `platform: linux/amd64`.

**Extracting tables** — add a `Dialect` to `modelstore/modelgen/read.py` with SQL returning
`KEY_COLUMNS` (and optionally `STAT_COLUMNS`). Those SELECTs run as probe cubes through
Cube's own driver, so no new database client is needed. `DIALECTS` is the single list of
drivers that can extract tables; a driver missing from it still gets tables, columns and types
from `information_schema`, and `read` records a note saying its cubes will have no joins and no
primary keys.

Statistics are optional. Without them the model still generates; the LLM just has less to
go on when deciding which numbers are worth aggregating.

## Changing model generation

`modelstore/modelgen/` has one module per stage. `steps.action` is the only way to run one — a
caller chooses *which* actions and in what order, never how, so the order rule and what a
failed step records cannot drift across callers. Before changing it, know the three
invariants:

1. **The LLM returns decisions, never YAML.** It picks from a menu derived from the
   database, and every choice is checked against that menu before anything is written. A
   hallucinated join is a silently wrong number.
2. **Cube is the validator.** A candidate model goes to the real Cube and Cube reports
   what is wrong. Do not add a YAML checker — it would be a second, weaker opinion about
   what Cube accepts.
3. **Nothing survives only in memory.** The four steps run minutes or days apart, so each
   writes what the next needs onto the warehouse's row. The views step cannot be
   rebuilt from the YAML on disk — it needs the join graph and the cube decisions.

New guards on the model's output belong in `MEASURE_RULES` in `decide.py`: a rule id, a
reason, a predicate. The id shows up in the rejection line, so failures stay countable.

## Changing the model editor

`modelstore/editing/`, `llm_turn/tools/editor.py` and `api/ide/` let a ref of the model be edited
and deployed. A ref is a whole, independent copy: no branch, no merge, no history. Each ref being
edited has a draft on this machine, and `editing.refs.deploy` is the only way a ref changes. Two
invariants hold before you touch it:

1. **The gate runs before the write, because the write is live.** Cube compiles a ref's new
   revision within seconds, with no restart to hide behind, so every deploy is first stored on a
   throwaway `check-…` ref and compiled there. A write path that skips this can take a ref to
   zero cubes.
2. **Impact is measured on the ref being deployed.** `impact.check` asks that ref's compiled
   catalog whether what each saved query reads is still served, against only the dashboards and
   Agents made on that ref.

The editor agent's tools deliberately exclude deploying and creating refs — those change what
people read, so they stay buttons on the page rather than something an agent can trigger
mid-conversation.

## Pull requests

Say what changed and how you verified it. For anything container- or model-dependent,
include the actual output — the numbers you got and what you compared them against. If
you removed a test, say what still covers the behaviour.
