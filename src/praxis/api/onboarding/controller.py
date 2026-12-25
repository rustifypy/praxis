"""Onboarding, from a warehouse's settings to a model: the deployment, its warehouses, what answers,
and running one stage as a job.

`start` is the only one that touches `app`, and it has to: a stage is a background job, so the
thing it reports progress to outlives the request that asked for it. It raises `jobs.Busy` rather
than a 409 — one job at a time is a fact about the runner, and which status code that is belongs
to the route.
"""

import contextlib
import time
from dataclasses import asdict, dataclass

from fastapi import HTTPException, Request

from ...core import deployenv, llm, preferences, warehouses
from ...core import deployment as connection
from ...core import jobs as job_runner
from ...core.deployment import Deployment
from ...core.warehouses import Warehouse
from ...modelstore import StoreError, definitions, modelgen
from ...modelstore.client import ADMIN_TIMEOUT_S, hidden, open_store, served_catalog
from ...modelstore.editing import drafts, refs, workspace
from ...modelstore.modelgen import drift, evidence, read, selection, steps
from ...modelstore.modelgen.steps import StepFailed
from ..ide import controller as ide
from ..support import state
from . import reachable
from .dto import Cancelled, Closure, JobSnapshot, SchemaTables, TableCatalog, TableRow

COMPOSE_FILE = "docker-compose.yml"

HEALTH_TTL_S = 15.0

ENV_PREFIXES = ("CUBEJS_DB_", "CUBEJS_AWS_")


async def render(service: str, deployment: Deployment) -> str:
    if service == "semantic":
        # Every row, a `removing` one included: a ref may still hold its cubes until the removal
        # finishes, and an undeclared data source fails the whole ref.
        return deployenv.semantic(deployment, await warehouses.listed())
    return deployenv.sandbox(deployment)


SERVICES = ("semantic", "sandbox")


async def found_warehouse(key: str) -> Warehouse:
    warehouse = await warehouses.get(key)
    if warehouse is None:
        raise HTTPException(404, f"there is no warehouse {key!r}")
    return warehouse


async def cached_tables(key: str) -> TableCatalog:
    """What the `read` stage cached for one warehouse. **Never touches the database** — this is
    read on every page build and once per checkbox tick."""
    carried = (await found_warehouse(key)).state
    schemas = steps.cached_introspection(carried)
    return TableCatalog(
        read=bool(schemas),
        read_at=carried.get("introspected_at") or 0,
        truncated=bool(carried.get("introspection_truncated")),
        notes=carried.get("introspection_notes") or [],
        selection=carried.get("selection") or {},
        schemas=[
            SchemaTables(
                schema_name=name,
                tables=[TableRow(**row) for row in selection.describe(schema)],
            )
            for name, schema in sorted(schemas.items())
        ],
    )


async def close_over(key: str, schema_name: str, tables: list[str] | None) -> Closure | None:
    """What a selection drags in, or `None` when that schema has not been read.

    Only the requested schema is rebuilt. This fires on every checkbox tick, and rebuilding every
    schema would reconstruct every `Column` of each one each time.
    """
    found = steps.cached_introspection((await found_warehouse(key)).state, schema_name)
    if schema_name not in found:
        return None
    schema = found[schema_name]
    picked = tables or []
    chosen = sorted(selection.closure(schema, picked))
    return Closure(
        tables=chosen,
        added=[table for table in chosen if table not in picked],
        cut_joins=selection.cut_joins(schema, chosen),
        keyless=[table for table in selection.keyless(schema) if table in chosen],
    )


def running(runner: job_runner.Runner) -> JobSnapshot:
    """The job in flight and its buffered narration, or an empty snapshot."""
    return JobSnapshot(**runner.job.snapshot()) if runner.job else JobSnapshot()


def cancel(runner: job_runner.Runner) -> Cancelled:
    """Ask the running job to stop. False when there was nothing to stop, which is not an error —
    the button can always be late."""
    return Cancelled(cancelled=runner.cancel())


async def start(
    app, key: str, stage: str, schema_name: str, tables: list[str] | None, ref: str
) -> JobSnapshot:
    """Run one stage for one warehouse as a job, answering as soon as the job exists.

    Raises `jobs.Busy` when one is already running. Does **not** validate the stage name: which
    stages exist is `evidence.STAGES`, and refusing an unknown one is a status code.

    `app` and `runner` are bound out here rather than read off the request inside the closure, so
    a finished request — and with it the whole ASGI scope — is not held alive for the minutes a
    describe takes.
    """
    runner = app.state.jobs

    async def work(job: job_runner.Job) -> None:
        job.current = stage
        runner.emit("step_start", step=stage)
        try:
            # Under the jobs lock, so nothing this process started is still using one.
            with contextlib.suppress(StoreError):
                async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
                    await workspace.sweep(store)
            # The build's ref, resolved once and recorded, so deleting it is refused while the
            # build runs and a default moved meanwhile does not split the build across two refs.
            try:
                async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
                    job.ref = await store.resolve(ref)
            except StoreError as exc:
                raise StepFailed(str(exc)) from None
            result = await modelgen.steps.action(
                stage,
                key=key,
                schema=schema_name,
                tables=tables,
                report=lambda name, payload: runner.emit("progress", step=name, **payload),
                ref=job.ref,
            )
        except StepFailed as exc:
            # Cube's own refusal is in the message; there are no container logs to add, since
            # the deployment runs wherever its owner put it.
            runner.emit("step_end", step=stage, ok=False, error=str(exc))
            raise
        finally:
            # A rebuild changes what Cube serves and nothing watches it for that.
            state.reloaded(app)
            job.current = ""
        runner.emit(
            "step_end",
            step=stage,
            ok=result.ok,
            summary=result.summary,
            notes=result.notes,
            errors=result.errors,
        )

    job = await runner.start([stage], work, key=key)
    return JobSnapshot(**job.snapshot())


# --- what is connected, and what is answering --------------------------------


async def find() -> Deployment:
    found = await connection.current()
    if found is None:
        raise HTTPException(404, "no warehouse has been added yet")
    return found


async def probe(app, deployment: Deployment) -> dict:
    hit = app.state.health
    now = time.monotonic()
    if hit and now - hit[0] < HEALTH_TTL_S:
        return hit[1]

    found = await reachable.alive(deployment)
    if not deployment.deployed:
        probed = {
            "health": reachable.Reached(False, "not deployed").as_dict(),
            "serving": None,
            "serving_state": serving_state(False, False, None),
        }
    else:
        result = await reachable.querying(deployment)
        served = await read_serving() if result.ok else None
        probed = {
            "health": result.as_dict(),
            "serving": served and served.__dict__,
            "serving_state": serving_state(True, result.ok, served),
        }
    probed["sandbox_reason"] = "" if found.ok else found.detail
    app.state.health = (now, probed)
    return probed


async def held_by(rows: list[Warehouse]) -> tuple[dict[str, list[str]], str, str]:
    """Which refs hold each warehouse's folders, the default ref, and why the store did not
    answer ("" when it did). Paths only — one listing per ref, no bodies."""
    holding: dict[str, list[str]] = {found.key: [] for found in rows}
    try:
        async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
            default = await store.resolve("")
            for ref in await store.refs():
                if hidden(ref.name):
                    continue
                for key in definitions.warehouses_in((await store.tree(ref.name))[1]):
                    holding.setdefault(key, []).append(ref.name)
    except StoreError as exc:
        return holding, "", str(exc)
    return holding, default, ""


def warehouse_view(found: Warehouse, refs: list[str], files: dict | None) -> dict:
    """One warehouse as every screen draws it. Its settings with their values, and a secret's
    name only: its value is not stored anywhere."""
    entities = definitions.read(files or {})[0]
    evidenced = evidence.of(entities, found.state, found.key)
    return {
        "key": found.key,
        "label": found.name,
        "description": found.description,
        "driver": found.driver,
        # What a warehouse page shows. None of it is secret: the compose route and
        # `compose_lines` carry the same values.
        "settings": found.settings,
        # Every name, secret ones included, so the edit form can show which fields are set.
        "set_keys": sorted({*found.settings, *found.secrets}),
        "secret_keys": found.secrets,
        "removing": found.removing,
        "modelled": found.modelled,
        "steps": found.steps,
        "last_check": found.last_check,
        # The ref the last build targeted, and every ref holding its folders now.
        "built_on": found.state.get("ref") or "",
        "refs": sorted(refs),
        # On the default ref.
        "cubes": list(evidenced.cubes),
        "views": list(evidenced.views),
    }


async def listed() -> list[dict]:
    rows = await warehouses.listed()
    holding, default, _ = await held_by(rows)
    files = await default_files(default)
    return [warehouse_view(found, holding.get(found.key, []), files) for found in rows]


async def default_files(default: str) -> dict:
    if not default:
        return {}
    try:
        async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
            return await store.files(default)
    except StoreError:
        return {}


# --- setup ------------------------------------------------------------------

# The wizard's steps, in order. Each is done by what is true now, never by a record of what the
# portal once did, so a model someone deleted or a key someone cleared reopens its step.
SETUP = (
    ("model", "Language model"),
    ("warehouse", "Warehouse"),
    ("semantic", "Semantic layer"),
    ("sandbox", "Sandbox"),
    ("data_model", "Data model"),
)


def setup_steps(
    deployment: Deployment | None, has_warehouse: bool, found: evidence.Evidence
) -> list[dict]:
    """Which of the wizard's steps are done — the one rule the wizard, the rail and `onboarded`
    all read. The sandbox is required here though only `run_python` needs it: skipped, it never
    gets set up. Cubes and not views, because enrichment is skippable in the wizard and
    reachable afterwards through the editor chat."""
    done = {
        "model": preferences.chosen() and not llm.problems(),
        "warehouse": has_warehouse,
        "semantic": bool(deployment and deployment.store_url),
        "sandbox": bool(deployment and deployment.sandbox_url),
        "data_model": found.done("cubes"),
    }
    return [{"id": id_, "title": title, "done": done[id_]} for id_, title in SETUP]


async def setup() -> dict:
    """The wizard's steps, answerable before there is a deployment row to read."""
    deployment = await connection.current()
    rows = await warehouses.listed()
    found = evidence.Evidence()
    if deployment and deployment.deployed:
        _, default, _ = await held_by(rows)
        found = evidence.of(definitions.read(await default_files(default))[0], {})
    listed = setup_steps(deployment, bool(rows), found)
    return {"steps": listed, "onboarded": all(step["done"] for step in listed)}


async def view(request: Request, deployment: Deployment) -> dict:
    probed = await probe(request.app, deployment)
    rows = await warehouses.listed()
    holding, default, store_error = await held_by(rows) if deployment.deployed else ({}, "", "")
    files = await default_files(default)
    found = evidence.of(definitions.read(files)[0], {})
    listed = setup_steps(deployment, bool(rows), found)
    carried = await connection.state()
    # What the running deployment has not been told yet, derived from each key's check.
    pending = connection.pending(carried, {found.key: found.last_check for found in rows})
    return {
        "store_url": deployment.store_url,
        # Not part of `deployed`: a deployment without a sandbox answers questions perfectly
        # well and just cannot run Python.
        "sandbox_url": deployment.sandbox_url,
        "deployed": deployment.deployed,
        "onboarded": all(step["done"] for step in listed),
        "steps": listed,
        "default_ref": default,
        "pending_apply": pending,
        "warehouses": [warehouse_view(found, holding.get(found.key, []), files) for found in rows],
        # What a pending warehouse's block in the running file should read, secrets blank:
        # the edit to make by hand when the page holds no answer with them typed in.
        "compose_lines": {
            found.key: deployenv.warehouse_lines(found)
            for found in rows
            if found.key in pending and not found.removing
        },
        "compose_datasources": deployenv.datasources_line(
            [found for found in rows if not found.removing]
        ),
        "health": probed["health"],
        "store_error": store_error,
        "serving": probed["serving"],
        "serving_state": probed["serving_state"],
        "sandbox_reason": probed["sandbox_reason"],
    }


async def read_view(request: Request) -> dict:
    """The whole body, which is the answer every write route here ends on."""
    return await view(request, await find())


# --- a warehouse's settings --------------------------------------------------


def envs(values: dict[str, str]) -> dict[str, str]:
    # A blank value is dropped, which is what makes it mean "keep what is stored" on an edit:
    # the form is never sent the password it would otherwise overwrite.
    envs = {}
    for key, value in values.items():
        name = key.strip().upper()
        if not name.startswith(ENV_PREFIXES):
            raise HTTPException(400, f"{key!r} is not a connection setting")
        if value.strip():
            envs[name] = value.strip()
    if refused := warehouses.refused_variables(envs):
        raise HTTPException(
            400,
            f"{', '.join(refused)} applies to every warehouse at once, so it cannot be set on one",
        )
    return envs


def checked_driver(driver: str) -> str:
    driver = driver.strip()
    if not driver:
        raise HTTPException(400, "pick the kind of database this is")
    if driver in warehouses.REFUSED_DRIVERS:
        raise HTTPException(400, f"{driver!r} cannot be one of several warehouses in one Cube")
    return driver


async def check(key: str) -> dict:
    """Whether the running Cube reaches this warehouse, recorded on the row.

    Started before anything is probed, and written only while it is still the latest check,
    so a slow check that finishes after a newer one cannot overwrite it."""
    found = await found_warehouse(key)
    check_id = await warehouses.start_check(key)
    failure = await read.reach(found)
    await warehouses.finish_check(key, check_id, "failed" if failure else "ok", failure)
    return (await found_warehouse(key)).last_check


# --- what Cube is serving ----------------------------------------------------
#
# `STATES` is what the browser's copy is keyed on, so these are the words a chip reads.


@dataclass
class Serving:
    cubes: int
    views: list[str]
    described: int


STATES = ("not deployed", "unreachable", "broken", "empty", "ok")


def serving_state(deployed: bool, ok: bool, served: "Serving | None") -> str:
    # `deployed` and not `running`: the portal starts nothing, so it can never observe a stop.
    if not deployed:
        return "not deployed"
    if not ok:
        return "unreachable"
    if served is None:
        return "broken"
    return "ok" if served.cubes else "empty"


async def read_serving(timeout: float = ADMIN_TIMEOUT_S) -> Serving | None:
    # Counted over cubes only: a view's members are the same members re-exported, so counting
    # every entity counts the model twice.
    try:
        catalog = await served_catalog(timeout=timeout)
        return Serving(
            cubes=sum(1 for entity in catalog.entities if not entity.is_view),
            views=[entity.name for entity in catalog.views],
            described=sum(1 for entity in catalog.entities if entity.description),
        )
    except StoreError:
        return None


# --- what changed in the warehouse -------------------------------------------


async def drifted(key: str, ref: str) -> dict:
    """What differs between the tables `read` last cached and warehouse `key`'s cubes on `ref`
    as its draft has them — the draft is the current model, so an edit not yet deployed counts.
    Never opens the warehouse: Re-read is what refreshes the tables compared against."""
    warehouse = await found_warehouse(key)
    schemas = steps.cached_introspection(warehouse.state)
    async with ide.store() as store:
        ref = await ide.resolved(store, ref)
        await workspace.ensure(store, ref)
    found = drift.compare(
        drafts.files(ref),
        schemas,
        key=key,
        driver=warehouse.driver,
        saved=await ide.saved_for(ref),
    )
    return {
        "ref": ref,
        "read": bool(schemas),
        "read_at": warehouse.state.get("introspected_at") or 0,
        "clean": found.clean,
        **asdict(found),
    }


async def add_new(key: str, ref: str, tables: list[str], columns: list[str]) -> dict:
    """Write the cubes and dimensions for new `tables` and `columns` into `ref`'s draft, and
    deploy nothing: the Model editor shows them as changes, and its Deploy compiles them.

    Staged first, so a draft never takes what a deploy would refuse. 409 while the ref is being
    deployed, which holds the same lock."""
    warehouse = await found_warehouse(key)
    schemas = steps.cached_introspection(warehouse.state)
    async with ide.store() as store:
        ref = await ide.resolved(store, ref)
        await workspace.ensure(store, ref)
        added = drift.additions(
            drafts.files(ref),
            schemas,
            key=key,
            driver=warehouse.driver,
            tables=tables,
            columns=columns,
        )
        if added.files:
            staged = await workspace.stage(store, ref, write=added.files)
            if not staged.ok:
                raise HTTPException(ide.STATUS.get(staged.kind, 400), staged.reason)
            async with refs.held(ref):
                for path, text in staged.write.items():
                    drafts.save(ref, path, text)
    return {
        "ref": ref,
        "cubes": added.cubes,
        "columns": added.columns,
        "files": sorted(added.files),
        "notes": added.notes,
    }
