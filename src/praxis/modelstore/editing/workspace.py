"""The one door every change to a model file goes through.

Both the HTTP routes in `api/ide` and the editor agent's tools come through here, so the two
cannot disagree about what a valid edit is. Three entry points, deliberately not interchangeable:

- `stage` is tiers 1-2 -- valid YAML, cubes append-only against **the ref as the draft read
  it**, views shaped the way Cube demands -- and it writes nothing anywhere.
- `validate` is `stage` plus a compile of the whole proposed model on a throwaway ref, and the
  saved queries it would newly break. It writes nothing served. This is the editor's Validate.
- `deploy` is `stage`, then `refs.deploy` with the whole draft. It *is* the deploy: the store
  replaces the ref's model in one request, and Cube serves it from the next query.

**The draft is the current model.** A ref being edited has a working copy on this machine
(`drafts`), and everything here reads it rather than the ref as stored. `write`/`delete` on
`stage` and `validate` are an *extra* overlay on top of it -- the editor agent gating a proposal
it has not written anywhere. A deploy carries the draft and no overlay.

**Every ref is editable, `main` included.** A ref is an independent model, deployed whole; nothing
regenerates one behind an editor's back except a build someone started on it, and a build leaves
a dirty draft stale rather than overwriting it.

A failure is an `Outcome` or a `Verdict`, never an exception. Both callers turn one into a status
code or into prose for the model, so a `StoreError` escaping this module would 500 a route and
kill a turn. `RefBusy` is the exception: a route turns it into a 409, and every editor tool
catches it.
"""

import time
from contextlib import suppress
from dataclasses import dataclass, field

from ...core import warehouses
from .. import grounding
from ..client import ModelStore, RefBusy, StoreError, hidden
from . import drafts, edits, impact, refs

# What a ref may hold, mirroring the store's own rule rather than trusting it. Refusing here
# means the reason is a sentence someone can act on instead of a 400 relayed from the store --
# and the editor needs the same rule client-side to know which files it may offer.
ALLOWED = (("cubes/", ".yml"), ("views/", ".yml"))

# How long a throwaway ref may live before `sweep` takes it: far past any compile (the store's
# validate waits 60 s), so a ref still in use is never swept from under its maker.
SWEEP_AFTER_S = 600.0


@dataclass
class Outcome:
    """Whether a change set may proceed, and what its paths resolved to.

    `kind` is why it was refused -- `ref | path | missing | rejected | store` -- and is what the
    routes turn into a status code. It is empty when nothing was refused.

    `write` and `delete` carry the change set with every path already resolved, so a caller that
    has asked `stage` never resolves a second time and cannot resolve differently when it does.
    """

    ok: bool
    kind: str = ""
    reason: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    write: dict[str, str] = field(default_factory=dict)
    delete: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    """What `validate` or `deploy` learned about the draft.

    Its own shape rather than more fields on `Outcome`, because `compiled`, `compile_error`,
    `member_errors` and `broken` are answers only Cube can give.

    `ok` is tiers 1-2 passing *and* Cube compiling it *and*, for a deploy, it landing. `kind` is
    `stage`'s kinds plus `rejected` (Cube refused it), `broken` (it newly breaks saved queries,
    and the deploy was not forced), `stale` (the ref moved under a dirty draft) and `changed` (it
    moved between reading and writing).
    """

    ok: bool
    kind: str = ""
    reason: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    compiled: bool = False
    compile_error: str = ""
    member_errors: dict[str, str] = field(default_factory=dict)
    # None when nothing compiled, so there was no catalog to check saved queries against.
    broken: impact.Impact | None = None
    # A deploy: whether the store took a new model, and the ref's rev afterwards.
    deployed: bool = False
    rev: int = 0


def resolve(path: str) -> tuple[str, str]:
    """The path a model file has inside a ref, or `('', reason)`.

    Shape only. The store resolves whatever it is given against the ref's own snapshot, so there
    is nothing on this machine to resolve against. An absolute path, a `..` segment and a dotted
    segment are therefore refused outright rather than stripped: stripping a leading `/` turns
    `/etc/passwd.yml` into a plausible relative path that the store would happily place inside
    the ref.

    It does not say whether the file exists. `stage` learns that from the store, and only for a
    delete, where absence is the thing worth reporting.
    """
    cleaned = path.strip()
    parts = cleaned.split("/")
    if (
        not cleaned
        or cleaned.startswith("/")
        or ".." in parts
        or any(part.startswith(".") for part in parts)
    ):
        return "", "a model file lives inside the model, so its path cannot leave it"

    if cleaned.startswith(f"{grounding.ROOT}/"):
        # Markdown Cube never reads, beside the model it describes: its own shape, its own rule.
        why = grounding.path_rule(cleaned)
        return ("", why) if why else (cleaned, "")
    if len(parts) > 3 or not any(
        cleaned.startswith(head) and cleaned.endswith(tail) for head, tail in ALLOWED
    ):
        # Cube compiles every *.yml anywhere under the model mount, not just cubes/ and views/,
        # so a stray one elsewhere is not inert — verified live, a single misplaced file took a
        # 13-cube model to zero with `Unexpected YAML key: name`.
        return "", (
            "a model file is cubes/<key>/<name>.yml or views/<key>/<name>.yml, or grounding "
            f"under {grounding.ROOT}/ — Cube ignores anything else in the model, so writing it "
            "would be a silent no-op"
        )
    return cleaned, ""


def editable(ref: str) -> Outcome | None:
    """None when this ref may be written to, an `Outcome` saying why not otherwise.

    One rule in one place, because the routes and the agent's tools both ask it. Every ref a
    person can name is editable, `main` included; a throwaway is praxis's own and never is.
    """
    if not ref or hidden(ref):
        return Outcome(False, "ref", f"no ref named {ref!r}")
    return None


def deployable(files: dict[str, str]) -> dict[str, str]:
    """What a deploy stores: the YAML Cube compiles and the grounding it never reads. Anything
    else a draft might hold is not part of a ref."""
    return {
        name: body
        for name, body in files.items()
        if name.endswith(".yml") or name.startswith(f"{grounding.ROOT}/")
    }


def certified_of(files: dict[str, str]) -> list[dict]:
    """The model's certified queries, in the shape `impact.check` reads saved queries in."""
    return [
        {"kind": "certified query", "where": a.path, "title": a.name, "query": a.query}
        for a in grounding.Grounding(files).certified
        if a.query is not None
    ]


def model_yaml(files: dict[str, str]) -> dict[str, str]:
    """Just the YAML, for the two things that only understand YAML.

    `edits.check` reads cube and view definitions and Cube compiles the same set, so both are
    asked about this subset — anything else on a ref has no definitions to freeze and nothing
    to compile.
    """
    return {name: body for name, body in files.items() if name.endswith(".yml")}


async def ensure(store: ModelStore, ref: str) -> None:
    """Read the ref into its draft, if what is on this machine is not this ref as the store
    holds it.

    Here rather than in the routes so every entry point is self-healing: the agent's tools and
    the HTTP surface both reach a ref through this module, and a missing draft is a ref nobody
    has opened yet rather than an error.

    **A clean draft is re-read whenever the store's revision has moved.** There is nothing to
    lose by doing it — a draft with no changes is a copy, not work — and it is what keeps a ref
    that moved underneath one from being read through a stale copy: a build, another deploy, or a
    name deleted and reused.

    A **dirty** draft is left alone even when the store has moved. That divergence is the
    staleness `origin` exists to make comparable, and it is reported rather than resolved:
    re-reading here would silently discard someone's edit.
    """
    if not drafts.exists(ref):
        drafts.sync(ref, await store.files(ref, refresh=True), await store.rev(ref))
        return
    if drafts.changes(ref).dirty:
        return
    origin, rev = drafts.origin_at(ref), await store.rev(ref)
    if origin is None or origin.rev != rev:
        drafts.sync(ref, await store.files(ref, refresh=True), rev)


async def forget(store: ModelStore, ref: str) -> None:
    """Delete the ref, and the draft that was a copy of it.

    One function because the two must not come apart: a working copy left behind by a dropped
    ref would let a reused name resurrect the old one.
    """
    await store.delete_ref(ref)
    drafts.drop(ref)


async def stage(
    store: ModelStore,
    ref: str,
    write: dict[str, str] | None = None,
    delete: list[str] | None = None,
) -> Outcome:
    """Tiers 1-2 over the draft plus an overlay, writing nothing.

    Tier 1 is the path and the YAML; tier 2 is `edits.check` -- cubes append-only, views free to
    be rewritten -- against **the ref as the draft read it** (`origin/`). A member the ref served
    is frozen because a tile or a query may name it.

    It refuses a delete of a file that is not there, which is the one existence question worth
    asking: a write to a path that does not exist yet is how every new view starts.
    """
    try:
        if refusal := editable(ref):
            return refusal
        await ensure(store, ref)

        resolved: dict[str, str] = {}
        removing: list[str] = []
        for path, text in (write or {}).items():
            relative, refused = resolve(path)
            if not relative:
                return Outcome(False, "path", refused)
            resolved[relative] = text
        for path in delete or []:
            relative, refused = resolve(path)
            if not relative:
                return Outcome(False, "path", refused)
            removing.append(relative)

        current = drafts.files(ref)
        if absent := [path for path in removing if path not in current]:
            return Outcome(False, "missing", f"no model file at {', '.join(absent)}")

        model = proposed(current, resolved, removing)
        result = edits.check(
            model_yaml(drafts.origin_files(ref)),
            model_yaml(model),
            await warehouses.known_keys(),
            await warehouses.removed_keys(),
        )
        if not result.ok:
            return Outcome(False, "rejected", result.as_message(), errors=result.errors)
        # Grounding never refuses a change: a rule that reads badly is still the owner's to keep,
        # and the warning says what is wrong with it.
        warned = result.warnings + grounding.Grounding(model).problems()
        return Outcome(True, warnings=warned, write=resolved, delete=removing)
    except StoreError as exc:
        # Not raised: both callers turn a refusal into a status code or into prose, and an
        # exception escaping here would 500 the route or kill the turn.
        return Outcome(False, "store", str(exc))


def proposed(current: dict[str, str], write: dict[str, str], delete: list[str]) -> dict[str, str]:
    """The whole model as it would be, not the diff: `edits.check` compares two complete models,
    which is how a view whose join_path lost its cube is caught in the same pass as the cube that
    went missing, and Cube compiles a model, never a change. Grounding included, because a ref is
    deployed whole and the grounding is part of it."""
    model = {**deployable(current), **deployable(write)}
    for path in delete:
        model.pop(path, None)
    return model


async def validate(
    store: ModelStore,
    ref: str,
    write: dict[str, str] | None = None,
    delete: list[str] | None = None,
    *,
    saved: list[dict],
) -> Verdict:
    """The editor's Validate: `stage`, then the whole proposed model compiled on a throwaway ref,
    and what it would newly break. Writes nothing served and leaves no check ref behind.

    `saved` is keyword-only with no default on purpose: the queries live in `core.boards`, which
    this package may not read, and a default of `()` would report "nothing breaks" for a change
    that breaks a board.
    """
    staged = await stage(store, ref, write, delete)
    if not staged.ok:
        return Verdict(
            False, staged.kind, staged.reason, errors=staged.errors, warnings=staged.warnings
        )
    try:
        model = proposed(drafts.files(ref), staged.write, staged.delete)
        trial = await refs.validate(store, ref, model, saved=saved, certified=certified_of(model))
    except StoreError as exc:
        return Verdict(False, "store", _unreachable(exc), warnings=staged.warnings)
    return Verdict(
        ok=trial.validation.compiled,
        kind="" if trial.ok else trial.kind,
        reason="" if trial.ok else trial.reason,
        warnings=staged.warnings + _flagged(trial),
        compiled=trial.validation.compiled,
        compile_error=trial.validation.compile_error,
        broken=trial.broken,
    )


async def deploy(store: ModelStore, ref: str, *, saved: list[dict], force: bool = False) -> Verdict:
    """The editor's Deploy: `stage`, then the whole draft through `refs.deploy`.

    A clean draft deploys nothing. A dirty draft whose ref moved since it was read is refused --
    the edits stay in the draft -- **unless the ref already holds exactly the draft**: that is our
    own deploy whose answer was lost, so the draft is re-synced and nothing is refused.

    `force` overrides newly broken saved queries and nothing else. A held lock raises `RefBusy`.
    """
    staged = await stage(store, ref)
    if not staged.ok:
        return Verdict(
            False, staged.kind, staged.reason, errors=staged.errors, warnings=staged.warnings
        )
    if not drafts.changes(ref).dirty:
        return Verdict(True, warnings=staged.warnings)
    model = proposed(drafts.files(ref), {}, [])
    try:
        origin, current = drafts.origin_at(ref), await store.rev(ref)
        if origin is None or origin.rev != current:
            theirs = await store.files(ref, refresh=True)
            if deployable(theirs) == model:
                drafts.sync(ref, theirs, current)
                return Verdict(True, warnings=staged.warnings, deployed=True, rev=current)
            return Verdict(
                False,
                "stale",
                f"{ref!r} changed since you opened it. Your edits are still in the draft: "
                "Discard draft, then re-apply them.",
                warnings=staged.warnings,
            )
        landed = await refs.deploy(
            store,
            ref,
            model,
            if_rev=origin.rev,
            saved=saved,
            certified=certified_of(model),
            force=force,
            # The origin becomes what was sent; `model/` is left alone, so a draft edit made
            # while Cube compiled shows as a change against the new origin rather than vanishing.
            after=lambda rev: drafts.adopt(ref, model, rev),
        )
    except RefBusy:
        raise
    except StoreError as exc:
        return Verdict(False, "store", _unreachable(exc), warnings=staged.warnings)
    return Verdict(
        ok=landed.ok,
        kind=landed.kind,
        reason=landed.reason,
        warnings=staged.warnings + _flagged(landed),
        compiled=landed.validation.compiled,
        compile_error=landed.validation.compile_error,
        broken=landed.broken,
        deployed=landed.ok,
        rev=landed.rev,
    )


def _flagged(landed: refs.Landed) -> list[str]:
    # A certified query the new model cannot answer is said, never refused: it is a warning that
    # the grounding needs fixing, not a reason the model may not change.
    if landed.flagged is None or landed.flagged.ok:
        return []
    return [line.removeprefix("- ") for line in landed.flagged.as_message().splitlines()[1:]]


def _unreachable(exc: StoreError) -> str:
    # One address, two things behind it, and the difference is the whole message: a failure from
    # the Cube half is Cube being unreachable -- not the edit's fault.
    return f"Cube did not answer: {exc}" if exc.where == "cube" else str(exc)


async def sweep(store: ModelStore, *, now: float | None = None) -> list[str]:
    """Delete throwaway refs older than `SWEEP_AFTER_S`, and their drafts. Returns their names.

    Run at the start of every job, under the jobs lock, so nothing this process started is
    still using one. The newest `check-` ref is kept whatever its age: a build Cube refused keeps
    its check ref for reading (`publish.install`), and the newest is the one a person was just
    shown. Every other throwaway is deleted by the code that made it, so one found here was left
    by a crash.
    """
    now = time.time() if now is None else now
    found = [r for r in await store.refs() if hidden(r.name)]
    checks = [r for r in found if r.name.startswith("check-")]
    newest = max(checks, key=lambda r: r.last_touch or 0.0).name if checks else None
    swept = []
    for r in found:
        if r.name == newest or r.last_touch is None or now - r.last_touch < SWEEP_AFTER_S:
            continue
        with suppress(StoreError):
            await store.delete_ref(r.name)
            swept.append(r.name)
        drafts.drop(r.name)
    return swept
