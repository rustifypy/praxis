"""Removing a warehouse: what it would take with it, then a job that takes its folders off every
ref and deletes its row.

Here and not in `modelstore` because it reads tiles and Agents, which the model store may not
know exist (`test_layering.FORBIDDEN`).

Two halves, and the confirm id is what joins them. The sheet asks `plan`, which deletes nothing
and answers with what would break and a `removal_id` hashing it; the job starts only for that id,
recomputed then, so what someone agreed to is what is removed. The job is safe to run again:
every step looks before it acts, and the refs holding the key are found live each time rather
than from a list, so a ref that appeared since the sheet is covered too.

Until the last step the row stays `removing`, so the hand-over still declares the key's data
source: a ref still holding a cube with `data_source: <key>` would otherwise fail as a whole.
"""

import hashlib
import json
from contextlib import suppress
from dataclasses import asdict, dataclass, field

from ...agents import runner
from ...core import boards, warehouses
from ...core import deployment as connection
from ...modelstore import StoreError
from ...modelstore.client import ADMIN_TIMEOUT_S, ModelStore, hidden, open_store
from ...modelstore.definitions import warehouse_of
from ...modelstore.editing import drafts, impact, refs
from ...modelstore.modelgen.steps import StepFailed
from ..support import state


def folders(key: str) -> tuple[str, str]:
    return f"cubes/{key}/", f"views/{key}/"


def holds(paths: list[str], key: str) -> bool:
    return any(path.startswith(folders(key)) for path in paths)


def names_key(query: dict, key: str) -> list[str]:
    """The members of `query` that belong to warehouse `key`. Read off the names, so a tile is
    found even when the model no longer serves what it asks for."""
    found: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for name, value in node.items():
                if name in ("member", "dimension") and isinstance(value, str):
                    found.add(value)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, str) and "." in item:
                    found.add(item)
                else:
                    walk(item)

    walk(query)
    return sorted(m for m in found if warehouse_of(m.split(".", 1)[0]) == key)


@dataclass
class Plan:
    """What removing `key` affects. Every list is what the person confirms."""

    key: str
    # `{id, board, title, members, already_broken}`: every tile on the default ref naming the key.
    tiles: list[dict] = field(default_factory=list)
    # Agents' prepared queries naming it: listed, never touched.
    prepared: list[dict] = field(default_factory=list)
    # Every ref holding its folders, and those it would leave with no model at all.
    refs: list[str] = field(default_factory=list)
    emptied: list[str] = field(default_factory=list)
    # Refs whose draft has unsaved edits under its folders, which go with it.
    drafts: list[str] = field(default_factory=list)

    @property
    def removal_id(self) -> str:
        what = {"tiles": [tile["id"] for tile in self.tiles], "refs": self.refs}
        what["drafts"] = self.drafts
        return hashlib.sha1(json.dumps(what, sort_keys=True).encode()).hexdigest()[:12]

    def as_dict(self) -> dict:
        return {**asdict(self), "removal_id": self.removal_id}


async def affected_tiles(store: ModelStore, key: str) -> list[dict]:
    """Every tile naming the key. Every board is on the default ref, so only its model says
    whether a tile already fails."""
    try:
        served = await store.catalog(await store.resolve(""), refresh=True)
    except StoreError:
        served = None
    found = []
    for board in await boards.list_dashboards():
        for tile in await boards.tiles(board.id):
            members = names_key(tile.query, key)
            if not members:
                continue
            broken = served is None or bool(impact.missing_members(tile.query, served)[0])
            found.append(
                {
                    "id": tile.id,
                    "board": board.title,
                    "title": tile.title,
                    "members": members,
                    "already_broken": broken,
                }
            )
    return found


async def plan(key: str) -> Plan:
    folder = folders(key)
    planned = Plan(key=key)
    async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
        for ref in await store.refs():
            if hidden(ref.name):
                continue
            _, paths = await store.tree(ref.name)
            if holds(paths, key):
                planned.refs.append(ref.name)
                if not [p for p in paths if p.endswith(".yml") and not p.startswith(folder)]:
                    planned.emptied.append(ref.name)
            if drafts.exists(ref.name):
                changed = drafts.changes(ref.name)
                if [p for p in [*changed.write, *changed.delete] if p.startswith(folder)]:
                    planned.drafts.append(ref.name)
        planned.tiles = await affected_tiles(store, key)
    planned.prepared = [
        {"where": entry["where"], "title": entry["title"], "members": members}
        for entry in runner.prepared_queries()
        if (members := names_key(entry["query"], key))
    ]
    planned.refs.sort()
    return planned


async def _assume_compiles(_store: ModelStore, _ref: str) -> refs.Validation:
    # A ref already failing to compile for a reason of its own is deployed without the check:
    # refusing it would stall the removal on someone else's error.
    return refs.Validation(compiled=True)


async def remove(key: str, report) -> dict:
    """The job's work. Raises `StepFailed` with what to do; returns a summary."""
    found = await warehouses.get(key)
    if found is None or not found.removing:
        raise StepFailed(f"warehouse {key!r} is not being removed")
    confirmed = found.state.get("removal") or {}
    folder = folders(key)
    saved, failed = [], []

    async with await open_store(timeout=ADMIN_TIMEOUT_S) as store:
        # Step 2: every ref holding the key, found now.
        for ref in await store.refs():
            rev, paths = await store.tree(ref.name)
            if not holds(paths, key) and not ref.name.startswith(
                (f"check-{key}-", f"probe-{key}-")
            ):
                continue
            if hidden(ref.name):
                with suppress(StoreError):
                    await store.delete_ref(ref.name)
                drafts.drop(ref.name)
                continue
            report("remove", {"ref": ref.name})
            files = await store.files(ref.name, refresh=True)
            kept = {path: text for path, text in files.items() if not path.startswith(folder)}
            compiles_now, _, _ = await store.validate(ref.name)

            def after(new_rev: int, name: str = ref.name, was: int = rev) -> None:
                if drafts.exists(name):
                    drafts.replace_scope(name, key, {}, new_rev, was=was)

            try:
                verdict = await refs.deploy(
                    store,
                    ref.name,
                    kept,
                    if_rev=rev,
                    check=None if compiles_now else _assume_compiles,
                    after=after,
                    wait=True,
                )
            except StoreError as exc:
                failed.append(f"{ref.name}: {exc}")
                continue
            if verdict.ok:
                saved.append(ref.name)
            else:
                failed.append(f"{ref.name}: {verdict.reason}")

        if failed:
            # Checked live, so a Retry, or an answer lost on the way back, is not mistaken for
            # nothing having happened.
            still = [
                name
                for name in confirmed.get("refs", [])
                if holds((await store.tree(name))[1], key)
            ]
            if len(still) == len(confirmed.get("refs", [])):
                await warehouses.abandon_removal(key)
                raise StepFailed(
                    f"nothing was removed: {'; '.join(failed)}. {key!r} is whole again."
                )
            raise StepFailed(f"removal of {key!r} is incomplete — retry it: {'; '.join(failed)}")

        # Step 3: breakage nobody confirmed. The removal stands; the tiles are left for a person.
        stored = set(confirmed.get("tiles", []))
        unconfirmed = [t for t in await affected_tiles(store, key) if t["id"] not in stored]
        if unconfirmed:
            named = ", ".join(f"{t['title']!r} on {t['board']!r}" for t in unconfirmed)
            raise StepFailed(
                f"{key!r} is off every ref, but {len(unconfirmed)} tile(s) nobody confirmed now "
                f"name it: {named}. Delete them or point them elsewhere, then retry."
            )

        # Step 4: the tiles someone agreed to lose.
        for tile_id in stored:
            await boards.set_tile_deleted(tile_id)

        # Step 6: nothing may still hold it, or the hand-over could no longer drop its source.
        left = [
            ref.name
            for ref in await store.refs()
            if not hidden(ref.name) and holds((await store.tree(ref.name))[1], key)
        ]
        if left:
            raise StepFailed(f"{', '.join(left)} still hold {key!r}'s files — retry the removal")

    await warehouses.delete(key)
    await connection.mark_pending(key, removed=True)
    return {"refs": saved, "tiles": len(stored)}


async def start(app, key: str, confirmed: Plan | None) -> dict:
    """Start the removal job. `confirmed` is the plan the person agreed to, for a first run; None
    is Retry, which reuses what was stored when that first run began — after step 2 the refs no
    longer hold the key, so tiles computed again would be empty.

    Raises `jobs.Busy` when a job is already running."""
    runner_ = app.state.jobs

    async def work(job) -> None:
        job.current = "remove"
        runner_.emit("step_start", step="remove")
        try:
            if confirmed is not None:
                # Step 1, under the jobs lock, in one statement.
                await warehouses.begin_removal(
                    key, [tile["id"] for tile in confirmed.tiles], confirmed.refs
                )
            summary = await remove(
                key, lambda name, payload: runner_.emit("progress", step=name, **payload)
            )
        except (StepFailed, StoreError) as exc:
            # The row may be gone or whole again; whichever, the step record says what happened.
            with suppress(Exception):
                await warehouses.save_step(key, "remove", {"status": "error", "error": str(exc)})
            runner_.emit("step_end", step="remove", ok=False, error=str(exc))
            raise StepFailed(str(exc)) from None
        finally:
            state.reloaded(app)
            job.current = ""
        runner_.emit("step_end", step="remove", ok=True, summary=summary, notes=[], errors={})

    job = await runner_.start(["remove"], work, key=key)
    return job.snapshot()
