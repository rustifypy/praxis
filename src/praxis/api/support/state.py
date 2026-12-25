"""What `app.state` holds, and the accessors that are not plain attributes.

There is no store handle here. The stores became modules reading `settings.db_path`, so a route
imports the one it needs rather than being handed an instance that carried nothing but a path.
The Cube session stays because it carries an *address*: an edited URL has to replace it.

`idle` and `reloaded` are here rather than beside any one router because three of them need each,
and the busy refusal was written out five times before it was one function — the message a person
reads is part of the rule, not a string each route gets to spell for itself.
"""

from fastapi import HTTPException

from ...agents import layout, revise, runner
from ...core import db, jobs, preferences, refs
from ...core import deployment as connection
from ...modelstore.client import Bound, ModelStore, StoreError


async def init_state(app) -> None:
    # One creator for the schema and the file mode, called once here rather than by each store,
    # where every call would be reflection round trips to create nothing.
    await db.create_tables()
    # Held in memory and replaced on every write, so a turn reads its model without a query.
    await preferences.load()
    # Before every chat, board and Agent was made on a named ref, `''` meant "the default".
    # Each is written down as the default it followed, once, so none moves when it moves.
    await refs.pin_blank()
    default = await refs.default()
    for name in runner.agents():
        directory = layout.agent_dir(runner.root(), name)
        if revise.unpinned(directory):
            revise.pin_ref(directory, default)
    app.state.jobs = jobs.Runner()
    # (monotonic time, probe), or None. See `connection.HEALTH_TTL_S`.
    app.state.health = None
    # Built on first use and rebuilt when the row's address or secret moves — see `cube`.
    app.state.cube = None
    app.state.cube_key = None


def idle(app) -> None:
    # One job at a time, machine-wide.
    if app.state.jobs.busy:
        raise HTTPException(409, "a job is running — wait for it to finish")


def reloaded(app) -> None:
    # Nothing to restart: Cube asks the store for the version of the ref it serves on every
    # request, so a commit is picked up on its own and only the cached probe is stale.
    app.state.health = None


async def gone(app, ref: str) -> bool:
    """Whether a ref something was made on has since been deleted, which is what lets a chat or
    a board that holds answers or tiles move to another one. Any other failure to bind is not
    an answer to that, so it is False."""
    try:
        await cube(app, ref)
    except HTTPException as exc:
        return exc.status_code == 410
    return False


async def cube(app, ref: str = "") -> Bound:
    """The app's store session, pinned to one ref: `''` is the default ref, resolved now.

    A held client carries an address, so an edited URL has to replace it rather than be ignored
    -- hence the key. Each caller binds once (a chat turn, a dashboard request, an MCP call), so
    moving the default reaches every consumer on its next binding."""
    deployment = await connection.current()
    if deployment is None or not deployment.store_url:
        raise HTTPException(503, "no Cube deployment is configured")
    key = (deployment.store_url, deployment.store_token)
    if app.state.cube_key != key:
        if app.state.cube is not None:
            await app.state.cube.aclose()
        app.state.cube = ModelStore.for_deployment(deployment)
        app.state.cube_key = key
    try:
        return app.state.cube.at(await app.state.cube.resolve(ref))
    except StoreError as exc:
        # A gone ref is 410: it existed, and something was still bound to it.
        raise HTTPException(410 if exc.missing else 502, str(exc)) from None
