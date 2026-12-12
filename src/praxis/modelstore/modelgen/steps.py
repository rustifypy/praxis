import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ...core import warehouses
from .. import definitions
from ..client import StoreError, open_store
from . import build, decide, evidence, publish, read, selection
from .evidence import STAGES, STEPS
from .warehouse import Schema, dump_schema, load_schema

# Synchronous progress sink. Returns `object` because the web's sink returns the Event it
# emitted; `_say` discards it, and awaiting it would kill the job on its first progress call.
Report = Callable[[str, dict], object]


class StepFailed(RuntimeError):
    # The message is shown to the user verbatim.
    pass


@dataclass
class StepResult:
    summary: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # Per-member problems Cube reported, which are non-fatal: a model that compiles with fewer
    # measures beats one that breaks at query time.
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _say(report: Report | None, stage: str, payload: dict) -> None:
    if report is not None:
        report(stage, payload)


# --- introspection, read once and cached -------------------------------------


async def found(key: str) -> warehouses.Warehouse:
    """The warehouse a stage runs for. One being removed is not built."""
    warehouse = await warehouses.get(key)
    if warehouse is None:
        raise StepFailed(f"there is no warehouse {key!r}")
    if warehouse.removing:
        raise StepFailed(f"warehouse {key!r} is being removed")
    return warehouse


async def introspect(key: str, report: Report | None = None) -> dict:
    _say(report, "cubes", {"message": "introspecting — probing the warehouse"})
    read_from = await found(key)
    try:
        introspected = await read.introspect(read_from)
    except StoreError as exc:
        raise StepFailed(str(exc)) from None
    if not introspected.schemas:
        raise StepFailed("the warehouse exposes no schemas")

    await warehouses.save_state(
        key,
        {
            "introspection": {name: dump_schema(s) for name, s in introspected.schemas.items()},
            "introspection_notes": introspected.notes,
            "introspection_truncated": introspected.truncated,
        },
    )
    return {
        "schemas": introspected.summary(),
        "notes": introspected.notes,
        "truncated": introspected.truncated,
    }


def cached_introspection(state: dict, only: str | None = None) -> dict[str, Schema]:
    # `only` rebuilds one schema. The picker fires this on every checkbox tick, and decoding
    # every schema would reconstruct every `Column` of each one each time.
    raw = state.get("introspection") or {}
    if only is not None:
        return {only: load_schema(raw[only])} if only in raw else {}
    return {name: load_schema(dumped) for name, dumped in raw.items()}


# --- step 2: cubes -----------------------------------------------------------


async def cubes(
    warehouse: warehouses.Warehouse,
    schema_name: str,
    tables: list[str] | None = None,
    report: Report | None = None,
    *,
    ref: str,
) -> StepResult:
    # Reading is its own action so the picker has something to show before this runs, but a
    # first run with nothing cached should not fail with "read it first". Decided here rather
    # than by each caller.
    key = warehouse.key
    state = warehouse.state
    if not cached_introspection(state):
        await introspect(key, report)
        state = (await found(key)).state

    read_in = cached_introspection(state)
    if schema_name not in read_in:
        available = ", ".join(sorted(read_in)) or "none"
        raise StepFailed(f"schema {schema_name!r} was not read — available: {available}")
    full = read_in[schema_name]

    chosen = (
        sorted(table.name for table in full.tables)
        if tables is None
        else sorted(selection.closure(full, tables))
    )
    if not chosen:
        # Installing nothing would delete a working model and report success.
        raise StepFailed(f"no tables selected from {schema_name!r}")

    schema = selection.filter_schema(full, chosen)
    notes = list(state.get("introspection_notes") or [])
    cut = selection.cut_joins(full, chosen)
    if cut:
        notes.append(f"joins dropped by the table selection: {', '.join(cut)}")
    if keyless := selection.keyless(schema):
        notes.append(
            f"no primary key on {', '.join(keyless)} — joins to these are omitted, "
            "since Cube rejects a joined cube without one"
        )

    naming = build.Naming(key, warehouse.driver, schema_name)
    try:
        emitted = build.emit_cubes(schema, naming)
    except build.NameClash as exc:
        raise StepFailed(str(exc)) from None
    notes += emitted.notes

    _say(report, "cubes", {"message": f"installing {len(emitted.bodies)} cubes"})
    # Descriptions rewrite and revalidate this model, so the per-member sweep waits until then
    # rather than running twice.
    validation = await publish.install(
        publish.build_files(emitted.bodies, naming), scope=key, ref=ref, members=False
    )
    if not validation.compiled:
        raise StepFailed(_rejected("the model", validation))

    # A new build: what describe and views decided was about the previous one.
    await warehouses.save_state(
        key,
        {
            "selection": {"schema": schema_name, "tables": chosen},
            "schema": dump_schema(schema),
            "bodies": emitted.bodies,
            "ref": ref,
        },
    )
    summary = {
        "tables": len(chosen),
        "cubes": len(emitted.bodies),
        "keys": sum(1 for table in schema.tables if table.primary_key),
        "joins": sum(len(body.get("joins") or []) for body in emitted.bodies.values()),
        "entities": len(validation.entities),
        "schema": schema_name,
        "ref": ref,
    }
    await warehouses.save_step(key, "cubes", _record(summary, notes))
    return StepResult(summary=summary, notes=notes)


# --- step 3: describe --------------------------------------------------------


async def describe(
    warehouse: warehouses.Warehouse, report: Report | None = None, *, ref: str
) -> StepResult:
    key = warehouse.key
    schema, bodies, naming = _built(warehouse)

    _say(report, "describe", {"message": "reading sample values"})
    menu = await build.build_menu(schema, naming, ref=ref)

    total = len(schema.tables)
    enrichment = decide.Enrichment()
    for index, table in enumerate(schema.tables, 1):
        _say(report, "describe", {"done": index - 1, "total": total, "table": table.name})
        await decide.describe_table(table, menu, enrichment, naming)
    _say(report, "describe", {"done": total, "total": total})

    _say(report, "describe", {"message": "installing, validating every measure"})
    validation = await publish.install(
        publish.build_files(bodies, naming, enrichment),
        scope=key,
        ref=ref,
        every_measure=True,
        enrichment=enrichment,
    )
    if not validation.compiled:
        raise StepFailed(_rejected("the described model", validation))

    if validation.member_errors:
        _say(
            report,
            "describe",
            {"message": f"{len(validation.member_errors)} members failed — repairing"},
        )
        await decide.repair(enrichment, schema, validation.member_errors, naming)
        validation = await publish.install(
            publish.build_files(bodies, naming, enrichment),
            scope=key,
            ref=ref,
            every_measure=True,
            enrichment=enrichment,
        )

    await warehouses.save_state(key, {"enrichment": enrichment.model_dump()})
    summary = {
        **enrichment.counts,
        "repaired": len(enrichment.repaired),
        "dropped": len(enrichment.dropped),
    }
    await warehouses.save_step(
        key,
        "describe",
        _record(summary, enrichment.rejected, validation.member_errors),
    )
    return StepResult(
        summary=summary,
        notes=enrichment.rejected,
        errors=validation.member_errors,
    )


# --- step 4: views -----------------------------------------------------------


async def views(
    warehouse: warehouses.Warehouse,
    report: Report | None = None,
    *,
    ref: str,
    others: set[str],
) -> StepResult:
    """`others` is every entity name on the target ref outside this warehouse, which a view
    name may not take."""
    key, state = warehouse.key, warehouse.state
    schema, bodies, naming = _built(warehouse)
    if "enrichment" not in state:
        raise StepFailed("run the describe step first — views are built from its decisions")
    enrichment = decide.Enrichment.model_validate(state["enrichment"])

    _say(report, "views", {"message": "choosing views over the join paths"})
    roots = build.view_roots(schema)
    taken = others | {body["name"] for body in bodies.values()}
    await decide.propose_views(roots, enrichment, naming, taken)

    _say(
        report,
        "views",
        {"message": f"installing {len(enrichment.views)} views, probing across joins"},
    )
    validation = await publish.install(
        publish.build_files(bodies, naming, enrichment),
        scope=key,
        ref=ref,
        every_measure=True,
        enrichment=enrichment,
    )
    if not validation.compiled:
        raise StepFailed(_rejected("the views", validation))

    await warehouses.save_state(key, {"enrichment": enrichment.model_dump()})
    summary = {
        "views": len(enrichment.views),
        "names": [view.name for view in enrichment.views],
        "entities": len(validation.entities),
    }
    await warehouses.save_step(
        key, "views", _record(summary, enrichment.rejected, validation.member_errors)
    )
    return StepResult(summary=summary, notes=enrichment.rejected, errors=validation.member_errors)


# --- shared -------------------------------------------------------------------


def _rejected(what: str, validation: publish.Validation) -> str:
    # The served model has not moved — that is the point of the check ref — so the message has
    # to say where the refused YAML is still readable.
    where = (
        f"\n\nIt is kept, read-only, at the {validation.rejected_at!r} ref; the ref it was "
        "built for has not changed."
        if validation.rejected_at
        else ""
    )
    return f"Cube rejected {what}:\n{validation.compile_error}{where}"


def _built(warehouse: warehouses.Warehouse) -> tuple[Schema, dict[str, dict], build.Naming]:
    state = warehouse.state
    if "schema" not in state or "bodies" not in state:
        raise StepFailed("run the cubes step first — nothing has been read from the database yet")
    naming = build.Naming(warehouse.key, warehouse.driver, state["selection"]["schema"])
    return load_schema(state["schema"]), state["bodies"], naming


def _record(
    summary: dict,
    notes: list[str] | None = None,
    errors: dict | None = None,
    failure: str = "",
) -> dict:
    # One step's stored record, as the panel renders it. Written only from `action`, so a
    # failed step cannot be recorded two different ways.
    return {
        "status": "error" if errors or failure else "done",
        "finished_at": time.time(),
        "summary": summary,
        "notes": list(notes or []),
        "errors": dict(errors or {}),
        "error": failure,
    }


# Stages that start a build, and may therefore target any ref. The others carry on the build
# `cubes` installed, on the ref it installed it on.
STARTS = ("read", "cubes")


async def action(
    name: str,
    *,
    key: str,
    schema: str = "",
    tables: list[str] | None = None,
    report: Report | None = None,
    ref: str = "",
) -> StepResult:
    """Run one stage for warehouse `key` against `ref`, `''` being the default ref, resolved
    once here so every install of the stage lands on the same ref even if the default moves
    meanwhile. `schema` blank is the driver's default schema.

    Nothing here writes a ref directly: `publish.install` is the only thing that does, it
    replaces only `key`'s folders, and it compiles on a check ref first. A step that fails leaves
    the ref exactly as it was, so there is no rollback to arrange."""
    if name not in STAGES:
        raise StepFailed(f"unknown action {name!r} — one of {', '.join(STAGES)}")

    warehouse = await found(key)
    schema = schema or definitions.DEFAULT_SCHEMA.get(warehouse.driver, "public")
    try:
        async with await open_store() as store:
            ref = await store.resolve(ref)
            files = await store.files(ref)
            known = {found.name for found in await store.refs()}
    except StoreError as exc:
        raise StepFailed(str(exc)) from None

    # A later stage builds on what `cubes` installed, so it runs where that went. A ref deleted
    # since counts as none.
    built_on = warehouse.state.get("ref") or ""
    if name not in STARTS and built_on in known and built_on != ref:
        raise StepFailed(
            f"warehouse {key!r} was last built on {built_on!r}; rebuild it there, or run every "
            "stage"
        )

    # A step may only run once the one before it has succeeded. Enforced here rather than in
    # the browser, which is advice — and shipped to it, so the advice cannot say otherwise.
    entities = definitions.read(files)[0]
    evidenced = evidence.of(entities, warehouse.state, key)
    if blocker := evidenced.blocked(name):
        raise StepFailed(f"run {blocker} first")

    try:
        if name == "read":
            result = StepResult(summary=await introspect(key, report))
        elif name == "cubes":
            result = await cubes(warehouse, schema, tables, report, ref=ref)
        elif name == "describe":
            result = await describe(warehouse, report, ref=ref)
        elif name == "views":
            others = {entity for entity in entities if definitions.warehouse_of(entity) != key}
            result = await views(warehouse, report, ref=ref, others=others)
        else:
            # The check above accepts anything in STAGES, so a name added there without a
            # branch here must be refused rather than fall through to `views`.
            raise StepFailed(f"{name!r} is a stage `action` does not run")
    except publish.Moved as exc:
        if name in STEPS:
            await warehouses.save_step(key, name, _record({}, failure=str(exc)))
        raise StepFailed(str(exc)) from None
    except StepFailed as exc:
        if name in STEPS:
            await warehouses.save_step(key, name, _record({}, failure=str(exc)))
        raise
    return result


async def generate(
    key: str,
    schema: str = "",
    tables: list[str] | None = None,
    enrich: bool = False,
    report: Report | None = None,
    ref: str = "",
) -> dict[str, StepResult]:
    # Every action in order, stopping at the first failure.
    planned = ["read", "cubes", *(["describe", "views"] if enrich else [])]
    return {
        name: await action(name, key=key, schema=schema, tables=tables, report=report, ref=ref)
        for name in planned
    }
