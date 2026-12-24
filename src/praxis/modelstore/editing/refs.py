"""The one deploy, and the one lock per ref.

A ref is an independent model, deployed whole. The same deploy replaces it whether a person
deployed an edit, a build installed a model, or a new ref was made from another; there is no
branch, no merge and no history.

`deploy` is five steps, always in this order:

1. `PUT check-<hex>/model` with the files, creating that throwaway ref. Nobody binds a throwaway,
   so nothing serves it.
2. Compile it there. The default check is the store's own probe; a build passes
   `publish.check`, which also probes members. A refusal returns Cube's error and deletes the
   check ref, unless `keep_rejected`; the real ref is untouched.
3. Impact, when `saved` is given: the saved queries bound to this ref that the new model
   **newly** breaks. Refused unless `force`.
4. **Under the ref's lock**, `PUT <ref>/model` with the same files and `if_rev`, then `after(rev)`
   (a draft update). A 409 is "changed since you opened it".
5. Delete the check ref; a 404 counts as done.

Step 1 exists only so a model Cube refuses never reaches a served ref.

**The lock is held for step 4 alone**, plus the draft routes while they write a draft and a ref
being deleted. Steps 1-3 can take a minute and hold nothing: `if_rev` catches any deploy that lands
meanwhile. Nothing holds the lock around `deploy`, so it is never taken twice. A route that finds it
held answers `RefBusy`; a job waits. Reads never wait.
"""

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field

from .. import definitions, grounding
from ..client import ModelStore, RefBusy, StoreError, throwaway
from . import impact

# One portal writes one store (D27), so a process-local lock is the whole of the arrangement.
_LOCKS: dict[str, asyncio.Lock] = {}


def _lock(ref: str) -> asyncio.Lock:
    return _LOCKS.setdefault(ref, asyncio.Lock())


@asynccontextmanager
async def held(ref: str, *, wait: bool = False):
    """Hold the ref's lock. A route passes `wait=False` and gets `RefBusy` when someone else
    holds it; a job waits its turn.

    Checked and taken with no await between, so two callers cannot both see it free."""
    lock = _lock(ref)
    if lock.locked() and not wait:
        raise RefBusy(ref)
    async with lock:
        yield


def busy(ref: str) -> bool:
    return _lock(ref).locked()


@dataclass
class Validation:
    """What Cube made of one model: whether it compiled, what it serves, and which members fail
    at query time."""

    compiled: bool = False
    compile_error: str = ""
    entities: list[str] = field(default_factory=list)
    member_errors: dict[str, str] = field(default_factory=dict)
    # The throwaway ref a rejected model was kept at, so the YAML Cube refused can be read.
    rejected_at: str = ""

    @property
    def ok(self) -> bool:
        return self.compiled and not self.member_errors


Check = Callable[[ModelStore, str], Awaitable[Validation]]


async def compiles(store: ModelStore, ref: str) -> Validation:
    """The default check: the store's compile probe, one request."""
    ok, error, cubes = await store.validate(ref)
    return Validation(compiled=ok, compile_error=error, entities=cubes)


@dataclass
class Landed:
    """What a deploy or a validate came to.

    `kind` is why it did not land -- `rejected` (Cube refused it), `broken` (it newly breaks saved
    queries), `changed` (the ref moved since it was read) -- and empty when it did. A store that
    cannot be reached raises `StoreError` instead: it is not an answer about the model.
    """

    ok: bool
    kind: str = ""
    reason: str = ""
    validation: Validation = field(default_factory=Validation)
    # None when nothing was checked: no `saved` given, or the model did not compile.
    broken: impact.Impact | None = None
    # Certified queries the new model cannot answer — all of them, not only the newly broken:
    # each is a warning, and one broken before is still wrong.
    flagged: impact.Impact | None = None
    # The ref's rev after the deploy, and whether the store made a new one.
    rev: int = 0
    changed: bool = False


async def _trial(
    store: ModelStore,
    ref: str,
    files: dict[str, str],
    *,
    check: Check | None,
    saved: list[dict] | None,
    force: bool,
    certified: list[dict] | None = None,
) -> tuple[str, Landed]:
    # Steps 1-3. The check ref is returned for the caller to delete or keep.
    checked = throwaway("check")
    await store.put_model(checked, files, if_rev=0)
    validation = await (check or compiles)(store, checked)
    if not validation.compiled:
        return checked, Landed(
            False, "rejected", f"Cube refused it: {validation.compile_error}", validation
        )
    broken = flagged = None
    if certified:
        flagged = impact.check(await store.catalog(checked, refresh=True), certified)
    if saved is not None:
        try:
            before = await store.catalog(ref, refresh=True)
        except StoreError:
            # A new ref, or one whose model does not compile now: nothing works yet, so
            # everything the new model breaks is new.
            before = None
        broken = impact.check(await store.catalog(checked, refresh=True), saved, before)
        if not broken.ok and not force:
            return checked, Landed(
                False, "broken", broken.as_message(), validation, broken, flagged=flagged
            )
    return checked, Landed(True, validation=validation, broken=broken, flagged=flagged)


async def validate(
    store: ModelStore,
    ref: str,
    files: dict[str, str],
    *,
    check: Check | None = None,
    saved: list[dict] | None = None,
    certified: list[dict] | None = None,
) -> Landed:
    """Steps 1-3 and 5: would this model compile, and what would it newly break. Writes nothing
    served and leaves no check ref. Breakage is reported, never refused: nothing is being
    deployed."""
    checked = ""
    try:
        checked, verdict = await _trial(
            store, ref, files, check=check, saved=saved, force=True, certified=certified
        )
        return verdict
    finally:
        if checked:
            with suppress(StoreError):
                await store.delete_ref(checked)


async def deploy(
    store: ModelStore,
    ref: str,
    files: dict[str, str],
    *,
    if_rev: int | None,
    check: Check | None = None,
    saved: list[dict] | None = None,
    certified: list[dict] | None = None,
    force: bool = False,
    keep_rejected: bool = False,
    after: Callable[[int], object] | None = None,
    wait: bool = False,
) -> Landed:
    """Replace `ref`'s whole model with `files`, if Cube compiles them. See the module docstring
    for the five steps.

    `if_rev` is the rev the caller read (0: the ref must not exist yet; None: no check, for a
    build that replaces whatever is there). `after` runs under the ref's lock with the new rev,
    so no other deploy can land between the store write and, say, a draft re-sync.
    """
    checked, keep = "", False
    try:
        checked, verdict = await _trial(
            store, ref, files, check=check, saved=saved, force=force, certified=certified
        )
        if not verdict.ok:
            keep = keep_rejected and verdict.kind == "rejected"
            if keep:
                verdict.validation.rejected_at = checked
            return verdict
        async with held(ref, wait=wait):
            try:
                put = await store.put_model(ref, files, if_rev=if_rev)
            except StoreError as exc:
                if exc.status != 409:
                    raise
                return Landed(
                    False,
                    "changed",
                    f"{ref!r} changed since you opened it"
                    if if_rev
                    else f"a ref named {ref!r} already exists",
                    verdict.validation,
                    verdict.broken,
                    flagged=verdict.flagged,
                )
            if after is not None and inspect.isawaitable(result := after(put.rev)):
                await result
        verdict.rev, verdict.changed = put.rev, put.changed
        return verdict
    finally:
        if checked and not keep:
            with suppress(StoreError):
                await store.delete_ref(checked)


def select(
    files: dict[str, str],
    *,
    warehouses: list[str] | None = None,
    entities: list[str] | None = None,
    removed: set[str] | frozenset[str] = frozenset(),
) -> tuple[dict[str, str], str]:
    """What a new ref copies from its source: `(files, refusal)`. The one definition of a
    selection, so the route and the picker cannot disagree about one.

    Neither list: everything. `warehouses`: every file under each key's folders — always
    self-contained, since a join or view across warehouses is refused at edit time. `entities`:
    those cubes and views of one warehouse, and everything they name must be chosen too. A
    missing name is refused, never filled in, with what needs it: Cube would refuse the model
    anyway, and a ref quietly larger than what was ticked is a surprise."""
    if warehouses is not None and entities is not None:
        return {}, "choose warehouses or entities, not both"
    if warehouses is not None:
        if gone := sorted(set(warehouses) & removed):
            return {}, f"{', '.join(gone)} was removed"
        folders = {key: (f"cubes/{key}/", f"views/{key}/") for key in warehouses}
        out = {
            path: text
            for path, text in files.items()
            if any(path.startswith(f) for f in folders.values())
        }
        if empty := sorted(k for k, f in folders.items() if not any(p.startswith(f) for p in out)):
            return {}, f"the ref it would copy holds nothing of {', '.join(empty)}"
    elif entities is not None:
        defined, _ = definitions.read(files)
        if unknown := sorted(set(entities) - set(defined)):
            return {}, f"the ref it would copy does not define {', '.join(unknown)}"
        keys = {definitions.warehouse_of(name) for name in entities}
        if len(keys) > 1:
            return (
                {},
                "chosen cubes and views come from one warehouse; choose whole warehouses instead",
            )
        if gone := sorted(keys & removed):
            return {}, f"{', '.join(gone)} was removed"
        chosen = set(entities)
        missing = [
            f"`{name}` names `{needed}`, which is not selected"
            for name in sorted(chosen)
            for needed in sorted(definitions.named_by(defined[name]) & set(defined) - chosen)
        ]
        if missing:
            return {}, "; ".join(missing)
        out = {defined[name].file: files[defined[name].file] for name in chosen}
    else:
        out = dict(files)
    if not out:
        return {}, "the ref it would copy holds no model files"
    # Grounding is the ref's, not a warehouse's, so a selection carries all of it: a rule may
    # name members of any warehouse, and one left behind is a rule nobody knows is gone.
    held = {path: text for path, text in files.items() if path.startswith(f"{grounding.ROOT}/")}
    return {**out, **held}, ""
