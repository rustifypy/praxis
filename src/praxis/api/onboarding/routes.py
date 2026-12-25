"""The onboarding routes, in the order the work happens.

Connecting is **two steps**, and the portal cannot do the middle one: `POST /warehouses` stores a
warehouse's settings (minting the deployment's secrets with the first) and answers once with
what it typed written in — the whole compose file for the first, the lines to change for any
later one — someone runs it, and `PUT /deployment` receives the addresses and checks each
before storing.
Building the model is what finishes it.

Two routers, because the nouns are two: `/deployment` and `/warehouses` are what is deployed,
`/pipeline` is the model being built out of it.

**Order is load-bearing on the pipeline router.** `POST /{key}/{stage}` is as broad as two path
parameters get, so it must stay below `/job` and `/job/stream`. `test_surface.py` asserts that;
it still has to read as deliberate.
"""

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from ...core import deployenv, warehouses
from ...core import deployment as connection
from ...core import jobs as job_runner
from ...core.warehouses import Warehouse
from ...modelstore.modelgen.evidence import STAGES
from ..support import state
from ..support.stream import sse
from . import assistant, controller, reachable, removal
from .controller import COMPOSE_FILE, SERVICES
from .dto import (
    Additions,
    Addresses,
    Cancelled,
    Closure,
    EditWarehouse,
    JobSnapshot,
    NewWarehouse,
    PreferenceChange,
    ProviderCheck,
    StageRequest,
    TableCatalog,
)

router = APIRouter(prefix="/api/onboarding")

# The model being built out of a warehouse. Its own router so `POST /{key}/{stage}` cannot reach
# past `/pipeline`.
pipeline = APIRouter(prefix="/api/onboarding/pipeline")


# --- setup ------------------------------------------------------------------


@router.get("/setup")
async def get_setup() -> dict:
    """The wizard's steps and whether each is done. Answers before any warehouse is added, which
    `/deployment` cannot: the language model is the first step."""
    return await controller.setup()


# --- the assistant -----------------------------------------------------------


@router.get("/assistant")
def get_assistant() -> dict:
    """The language model, every provider's fields and the limits, each with the environment
    variable that overrides it. No key is ever in it."""
    return assistant.view()


@router.put("/assistant")
async def change_assistant(body: PreferenceChange) -> dict:
    return await assistant.change(body.values)


@router.post("/assistant/providers/{prefix}/check")
async def check_provider(prefix: str, body: ProviderCheck) -> dict:
    """One short message to the model as typed; stored only if it answers."""
    return await assistant.check(prefix, body.model, body.values, body.use)


@router.delete("/assistant/providers/{prefix}/key")
async def forget_key(prefix: str) -> dict:
    return await assistant.forget_key(prefix)


# --- the deployment ----------------------------------------------------------


@router.get("/deployment")
async def get_deployment(request: Request) -> dict | None:
    """Addresses, what answers, what the running deployment owes, the default ref and every
    warehouse. None before the first warehouse is added."""
    found = await connection.current()
    if found is None:
        return None
    return await controller.view(request, found)


@router.get("/deployment/{service}/compose")
async def compose(service: str) -> Response:
    """The compose file for one service, the deployment's secrets included, as a download. No
    side effects. A warehouse's password is never in it — praxis does not have one — so each
    is left as `""` for whoever runs it to fill in."""
    try:
        if service not in SERVICES:
            raise HTTPException(404, f"no such service {service!r} — one of {', '.join(SERVICES)}")
        text = await controller.render(service, await controller.find())
        return Response(
            text,
            media_type="application/yaml",
            headers={"Content-Disposition": f'attachment; filename="{COMPOSE_FILE}"'},
        )
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from None


@router.put("/deployment")
async def deployed(body: Addresses, request: Request) -> dict:
    """Step two of connecting: what was run, and where.

    Each address is checked before it is stored, so one that does not answer never has to be
    undone. Whichever passed is saved and the rest is reported — the same call follows a
    deployment that moved.
    """
    deployment = await controller.find()
    checked = {}
    for service, url in (("semantic", body.store_url), ("sandbox", body.sandbox_url)):
        if url.strip():
            checked[service] = await reachable.test(deployment, service, url.strip())

    passed = {service: result.ok for service, result in checked.items()}
    await connection.patch(
        store_url=body.store_url.strip() if passed.get("semantic") else None,
        sandbox_url=body.sandbox_url.strip() if passed.get("sandbox") else None,
    )
    state.reloaded(request.app)
    return {
        "checked": {service: result.as_dict() for service, result in checked.items()},
        "deployment": await controller.read_view(request),
    }


@router.post("/deployment/applied")
async def applied(request: Request) -> dict:
    """ "I've run the hand-over again." Forgets removed keys, which no check can settle — there is
    nothing left to check — and checks every key still pending, which settles each that passes.
    """
    pending = (await connection.state()).get("pending_apply") or {}
    await connection.forget_pending([key for key, entry in pending.items() if entry.get("removed")])
    for key, entry in pending.items():
        if not entry.get("removed") and await warehouses.get(key) is not None:
            await controller.check(key)
    state.reloaded(request.app)
    return await controller.read_view(request)


# --- warehouses --------------------------------------------------------------


@router.get("/warehouses")
async def list_warehouses() -> list[dict]:
    """Every warehouse, with its last check, the refs holding it, the ref it was last built on,
    and its steps."""
    return await controller.listed()


@router.post("/warehouses")
async def add_warehouse(body: NewWarehouse, request: Request) -> dict:
    """Add a warehouse; the first one creates the deployment and mints its secrets. Starts
    nothing: the running deployment learns of it when the hand-over is run again.

    A password, token or key is not stored. The answer's `handover` is the only place it is
    written: for the first warehouse the whole compose file, and for a later one the lines to
    add to the file already running. It is forgotten when the request ends."""
    state.idle(request.app)
    key = body.key.strip()
    if refusal := warehouses.valid_key(key):
        raise HTTPException(400, refusal)
    driver = controller.checked_driver(body.driver)
    existing = await warehouses.get(key)
    if existing is not None:
        raise HTTPException(
            409,
            f"removal of {key!r} is incomplete — retry it"
            if existing.removing
            else f"there is already a warehouse {key!r}",
        )
    if len(await warehouses.listed()) >= warehouses.MAX_WAREHOUSES:
        raise HTTPException(
            409, f"a deployment holds at most {warehouses.MAX_WAREHOUSES} warehouses"
        )

    typed = controller.envs(body.values)
    if owed := deployenv.missing(driver, typed):
        raise HTTPException(400, f"still needs {', '.join(owed)}")
    settings, secrets = warehouses.split(typed)

    deployment = await connection.ensure()
    await warehouses.add(
        Warehouse(
            key=key,
            driver=driver,
            label=body.label.strip(),
            description=body.description,
            settings=settings,
            secrets=sorted(secrets),
        )
    )
    await connection.mark_pending(key)
    state.reloaded(request.app)
    rows = [found for found in await warehouses.listed() if not found.removing]
    [added] = [found for found in rows if found.key == key]
    handover = {
        "key": key,
        "lines": deployenv.warehouse_lines(added, secrets),
        "replace": False,
        "datasources": deployenv.datasources_line(rows),
    }
    if len(rows) == 1:
        handover["compose"] = deployenv.semantic(deployment, rows, {key: secrets})
    return {**await controller.read_view(request), "handover": handover}


@router.patch("/warehouses/{key}")
async def edit_warehouse(key: str, body: EditWarehouse, request: Request) -> dict:
    """Label, description and settings. A changed setting resets the check and marks the key
    pending, since the running deployment still has the old one. The answer's `handover` is
    the lines to change in the running file, typed secrets written in and not stored.

    A new driver is a different database: its settings replace the stored ones rather than
    merging, and every step, cached table and check goes with the old one. Refused once the
    warehouse is modelled, because every name and quoted identifier was decided for its driver.
    """
    found = await controller.found_warehouse(key)
    if found.removing:
        raise HTTPException(409, f"warehouse {key!r} is being removed")
    typed = None
    driver = None
    if body.driver is not None and body.driver.strip() != found.driver:
        if found.modelled:
            raise HTTPException(
                409,
                f"warehouse {key!r} is modelled, so its driver is fixed — remove it and add it "
                "again to change the kind of database",
            )
        state.idle(request.app)
        driver = controller.checked_driver(body.driver)
        typed = controller.envs(body.values)
        if owed := deployenv.missing(driver, typed):
            raise HTTPException(400, f"still needs {', '.join(owed)}")
    elif body.values:
        state.idle(request.app)
        typed = controller.envs(body.values)

    settings = secrets = None
    said: dict[str, str] = {}
    if typed is not None:
        stored, said = warehouses.split(typed)
        if driver is None:  # merged into what is stored
            settings = {**found.settings, **stored}
            secrets = sorted({*found.secrets, *said})
        else:  # a different database: what was stored goes
            settings, secrets = stored, sorted(said)
    await warehouses.update(
        key,
        label=body.label.strip() if body.label is not None else None,
        description=body.description,
        driver=driver,
        settings=settings,
        secrets=secrets,
    )
    if driver is not None:
        await warehouses.reset(key)
    elif typed is not None:
        await warehouses.forget_check(key)
    if typed is not None:
        await connection.mark_pending(key)
    state.reloaded(request.app)
    handover = None
    if typed is not None:
        changed = await warehouses.get(key)
        handover = {
            "key": key,
            # A new driver is a new block; otherwise only what was typed changes.
            "lines": deployenv.warehouse_lines(changed, said)
            if driver is not None
            else [
                deployenv.setting_line(deployenv.decorate(key, name), value)
                for name, value in sorted(typed.items())
            ],
            "replace": driver is not None,
            "datasources": None,
        }
    return {**await controller.read_view(request), "handover": handover}


@router.delete("/warehouses/{key}")
async def remove_warehouse(key: str, request: Request, confirm: str = "") -> dict:
    """Remove a warehouse from every ref, its tiles with it, then its row.

    Without `confirm`, or with an id that no longer matches, nothing happens: 409 with what it
    would affect and the `removal_id` that confirms exactly that. With the matching id, the job
    starts. Agents' prepared queries are listed and never touched."""
    found = await controller.found_warehouse(key)
    if found.removing:
        raise HTTPException(409, f"removal of {key!r} is incomplete — retry it")
    state.idle(request.app)
    planned = await removal.plan(key)
    if confirm != planned.removal_id:
        detail = (
            f"what removing {key!r} affects has changed; review it again"
            if confirm
            else f"removing {key!r} affects what is listed; confirm with its removal_id"
        )
        raise HTTPException(409, {"message": detail, "plan": planned.as_dict()})
    try:
        return await removal.start(request.app, key, planned)
    except job_runner.Busy as exc:
        raise HTTPException(409, f"a job is already running — {exc}") from None


@router.post("/warehouses/{key}/remove/retry")
async def retry_removal(key: str, request: Request) -> dict:
    """Run an incomplete removal again, from what was confirmed when it began."""
    found = await controller.found_warehouse(key)
    if not found.removing:
        raise HTTPException(409, f"{key!r} is not being removed")
    if "removal" not in found.state:
        await warehouses.abandon_removal(key)
        raise HTTPException(409, f"nothing was confirmed for {key!r}; remove it again")
    state.idle(request.app)
    try:
        return await removal.start(request.app, key, None)
    except job_runner.Busy as exc:
        raise HTTPException(409, f"a job is already running — {exc}") from None


@router.post("/warehouses/{key}/check")
async def check_warehouse(key: str) -> dict:
    """Whether the running Cube reaches the warehouse, recorded as its last check. A check that
    passes after the key was marked pending is what settles the pending Apply."""
    return await controller.check(key)


@router.get("/warehouses/{key}/tables", response_model=TableCatalog)
async def read_tables(key: str) -> TableCatalog:
    """The warehouse's tables as the `read` stage cached them, one row per table for the picker.
    Never opens the database: this is answered on every page build and on every checkbox tick."""
    return await controller.cached_tables(key)


@router.get("/warehouses/{key}/drift")
async def read_drift(key: str, ref: str = "") -> dict:
    """What the warehouse has that the model on `ref` (blank: the default) does not, and what
    the model reads that the warehouse no longer has, with everything that names it. Compared
    against the tables last read — `POST /pipeline/{key}/read` reads them again."""
    return await controller.drifted(key, ref)


@router.post("/warehouses/{key}/drift")
async def add_drift(key: str, body: Additions) -> dict:
    """Add new tables and columns to `ref`'s draft as cubes and dimensions. Deploys nothing; the
    Model editor shows the changes and deploys them. 409 while the ref is being deployed."""
    return await controller.add_new(key, body.ref, body.tables, body.columns)


@router.post("/warehouses/{key}/closure", response_model=Closure)
async def read_closure(key: str, body: StageRequest) -> Closure:
    """The tables a selection drags in through its joins, plus what it cannot join at all.
    404 when that schema has not been read — there is nothing cached to close over."""
    found = await controller.close_over(key, body.schema_name, body.tables)
    if found is None:
        raise HTTPException(404, f"schema {body.schema_name!r} has not been read")
    return found


# --- building the model ------------------------------------------------------


@pipeline.get("/job", response_model=JobSnapshot)
async def read_job(request: Request) -> JobSnapshot:
    """The running job and its buffered events, so a page refresh re-attaches to the narration.
    Answers `{"id": null}` and never a 404 when nothing is running: nothing is wrong."""
    return controller.running(request.app.state.jobs)


@pipeline.delete("/job", response_model=Cancelled)
async def cancel_job(request: Request) -> Cancelled:
    """Ask the running job to stop, and say whether there was one.
    False is a normal answer, not an error — the button can always land after the job ended."""
    return controller.cancel(request.app.state.jobs)


@pipeline.get("/job/stream")
async def stream_job(request: Request) -> StreamingResponse:
    """The running job's narration as server-sent events, replayed from its buffer on connect.
    No `response_model`: a job is subscribed to rather than awaited, so a three-minute describe
    does not hold a request open."""
    return sse(request.app.state.jobs.watch())


# Below every fixed-segment route above it. See the module docstring.
@pipeline.post("/{key}/{stage}", response_model=JobSnapshot)
async def run_stage(key: str, stage: str, body: StageRequest, request: Request) -> JobSnapshot:
    """Start one stage for one warehouse as a job, on `ref` (blank: the default ref), and answer
    with its snapshot as soon as the job exists. 404 for a name that is not one of the four
    stages or a warehouse that does not exist, and 409 when a job is already running — one at a
    time, machine-wide."""
    if stage not in STAGES:
        raise HTTPException(404, f"no such stage {stage!r} — one of {', '.join(STAGES)}")
    if (await controller.found_warehouse(key)).removing:
        raise HTTPException(409, f"{key!r} is being removed")
    try:
        return await controller.start(
            request.app, key, stage, body.schema_name, body.tables, body.ref
        )
    except job_runner.Busy as exc:
        raise HTTPException(409, f"a job is already running — {exc}") from None
