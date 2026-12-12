"""The editor routes: the refs, a ref's draft, Validate and Save, and the editor chat.

**Answers 200 for a model the gate or Cube refuses.** A rejection is the answer to the question,
not a failed request — the editor renders the reasons in one banner, and splitting them across a
400 and a 200 would make one button read two code paths. Only a bad *request* is a status code:
a path is not a model file, a delete names nothing, the ref moved under the draft, someone else
is saving it, or the store is unreachable.

There is no diff, merge or commit: a ref is an independent model, edited directly and saved
whole (docs/adr/0011). The ref routes are not jobs, so they do not wait for one.
"""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ...agents import runner
from ...core import refs as ref_rows
from ...core import transcript, warehouses
from ...llm_turn.turn import stream_edit_turn
from ...modelstore import StoreError, definitions, model_files, served_catalog
from ...modelstore.client import hidden, open_store
from ...modelstore.editing import drafts, impact, refs, workspace
from ...modelstore.modelgen import publish
from ..mcp import controller as mcp_controller
from ..support import state
from ..support.stream import turn_stream
from . import controller
from .controller import STATUS
from .dto import Draft, FileBody, Message, NewRef, Question, RefPatch, SaveRef

router = APIRouter(prefix="/api/ide")


@router.get("/model")
async def served_model(ref: str = "") -> dict:
    """The compiled model for one ref — every entity, every member, and the file each came from.
    `''` is the default ref.

    Takes a ref because one Cube compiles every ref independently, so this is answerable for any
    ref and not only the default. It is how someone checks that the view they just saved exposes
    the members they meant.

    Which file defines each entity is read from the store rather than assumed from
    `cubes/<name>.yml`, because a hand-edited model may put a cube anywhere.
    """
    if ref:
        controller.named(ref)
    # A name's prefix is a key only if a warehouse has it: a flat file from before warehouses
    # (`dim_stores`) would otherwise group under a warehouse called `dim`.
    known = {row.key for row in await warehouses.listed()}
    try:
        stored = await model_files(ref)
    except StoreError:
        # One of the two halves being unreachable must not hide the other: without the store
        # nothing names the file an entity came from, and Cube can still say what it serves.
        stored = {}
    defined, _ = definitions.read(stored)

    try:
        catalog = await served_catalog(ref=ref)
    except StoreError as exc:
        # Cube being unreachable does not stop the editing: the files are still readable.
        return {
            "serving": False,
            "error": str(exc)[:400],
            "entities": [],
            "unloaded": sorted({entity.file for entity in defined.values()}),
        }

    return {
        "serving": True,
        "error": "",
        # Shipped rather than recomputed in the browser: counting over cubes only is a fact
        # about the model, not about the panel.
        "counts": asdict(catalog.counts()),
        # Defined in the model but absent from what Cube serves — a file that did not compile.
        "unloaded": sorted(
            {
                entity.file
                for entity in defined.values()
                if entity.name not in {served.name for served in catalog.entities}
            }
        ),
        "entities": [
            {
                "name": entity.name,
                "file": defined[entity.name].file if entity.name in defined else "",
                "is_view": entity.is_view,
                # The key it belongs to, "" for a name no warehouse could have made.
                "warehouse": key if (key := definitions.warehouse_of(entity.name)) in known else "",
                "title": entity.title,
                "description": entity.description,
                "ai_context": entity.ai_context,
                "folders": [asdict(folder) for folder in entity.folders],
                "draws_from": catalog.draws_from(entity),
                "exposed_by": catalog.exposed_by(entity),
                "members": [
                    {
                        "id": member.id,
                        "name": member.id.rpartition(".")[2],
                        "kind": member.kind,
                        "type": member.type,
                        "title": member.title,
                        "description": member.description,
                        "ai_context": member.ai_context,
                        "granularities": member.granularities,
                        "operators": member.valid_operators,
                        "alias": member.alias_member,
                        "exposed_by": (
                            [] if entity.is_view else catalog.exposure.get(member.id, [])
                        ),
                    }
                    for member in entity.members
                ],
            }
            for entity in catalog.entities
        ],
    }


@router.get("/model/summary")
async def summary(request: Request, refresh: bool = False) -> dict:
    """One line per entity, for the chat page: the example questions and the header's link.

    The same object `GET /api/model` returns in full — cut down because a transcript needs the
    shape of the model and the data page needs every member of it."""
    cube = await state.cube(request.app)
    catalog = await cube.catalog(refresh=refresh)
    return {
        "cube_url": cube.root,
        "entities": [
            {
                "name": entity.name,
                "view": entity.is_view,
                "members": len(entity.members),
                "description": entity.description,
            }
            for entity in catalog.entities
        ],
    }


# --- refs ---------------------------------------------------------------------


@router.get("/refs")
async def list_refs() -> dict:
    """The store's refs, labelled from this machine's rows. The store is the list: a ref with no
    row is shown under its name. Throwaways are left out, except the `check-` refs a build kept
    because Cube refused their model, which are listed apart."""
    rows = {found.key for found in await warehouses.listed()}
    async with controller.store() as store:
        found = await store.refs()
        default = await store.resolve("")
        trees = {ref.name: (await store.tree(ref.name))[1] for ref in found if not hidden(ref.name)}
    labels = await ref_rows.rows()
    out = []
    for ref in found:
        if hidden(ref.name):
            continue
        row = labels.get(ref.name)
        paths = trees[ref.name]
        out.append(
            {
                "name": ref.name,
                "label": (row and row.label) or ref.name,
                "description": (row and row.description) or "",
                "created_from": (row and row.created_from) or "",
                "default": ref.name == default,
                "rev": ref.rev,
                "dirty": drafts.exists(ref.name) and drafts.changes(ref.name).dirty,
                # Which warehouses it holds, and files outside every warehouse's folders.
                "warehouses": sorted(definitions.warehouses_in(paths)),
                "stray": definitions.stray(paths, rows),
                "uses": await controller.uses(ref.name, is_default=ref.name == default),
            }
        )
    out.sort(key=lambda r: (not r["default"], r["name"]))
    return {
        "default": default,
        "max_refs": ref_rows.MAX_REFS,
        "refs": out,
        "rejected": sorted(r.name for r in found if hidden(r.name) and r.name.startswith("check-")),
    }


@router.post("/refs")
async def create_ref(body: NewRef) -> dict:
    """A new ref, copied from another (`from`, `''` being the default) by `selection`.

    One save with `if_rev=0`: the store creates the ref holding exactly the selected files,
    already compiled on a check ref, so it never serves anything else first. A 409 means the
    name was taken in the meantime, and nothing is deleted. Nothing binds a new ref, so there is
    no impact to check.
    """
    # A copy made mid-removal could carry the warehouse's files past the removal's last look.
    if going := sorted(w.key for w in await warehouses.listed() if w.removing):
        raise HTTPException(409, f"{', '.join(going)} is being removed; make the ref afterwards")
    async with controller.store() as store:
        names = {r.name for r in await store.refs() if not hidden(r.name)}
        if error := ref_rows.invalid_name(body.name, names):
            raise HTTPException(400, error)
        if len(names) >= ref_rows.MAX_REFS:
            raise HTTPException(
                409, f"there are already {ref_rows.MAX_REFS} refs; delete one to make another"
            )
        source = await controller.resolved(store, body.from_ref)
        files, refusal = refs.select(
            await store.files(source, refresh=True),
            warehouses=body.warehouses if body.selection == "warehouses" else None,
            entities=body.entities if body.selection == "entities" else None,
            removed=await warehouses.removed_keys(),
        )
        if refusal:
            raise HTTPException(400, refusal)
        # A draft left by a ref of this name that was deleted elsewhere must not be read as this
        # one's.
        drafts.drop(body.name)
        landed = await refs.save(store, body.name, files, if_rev=0)
        if not landed.ok:
            raise HTTPException(409 if landed.kind == "changed" else 400, landed.reason)
        try:
            await ref_rows.create(
                body.name, label=body.label, description=body.description, created_from=source
            )
        except Exception:
            # No row means no label, not no ref; but a create that half-happened is worse than
            # one that did not, so the ref goes too.
            await workspace.forget(store, body.name)
            raise
    return await list_refs()


@router.patch("/refs/{ref}")
async def patch_ref(ref: str, body: RefPatch) -> dict:
    """Its label and description. The name never changes: every consumer stores it."""
    controller.named(ref)
    async with controller.store() as store:
        await store.rev(ref)  # 404 for a ref the store does not have
    await ref_rows.update(ref, label=body.label, description=body.description)
    return await list_refs()


@router.post("/refs/{ref}/default")
async def make_default(ref: str, request: Request, force: bool = False) -> dict:
    """Move the default pointer to this ref. Nothing is rewritten: every consumer stores `''`
    for the default and resolves it when it binds, so all of them move at once.

    Without `force`, answers the impact first: the saved queries on the default, checked against
    this ref's model, and only those it newly breaks compared with the current default's. With
    nothing broken, or with `force` (**Make default anyway**), it moves.
    """
    controller.named(ref)
    async with controller.store() as store:
        current = await store.resolve("")
        await store.rev(ref)
        if ref == current:
            return {"moved": False, "default": current, "impact": None}
        try:
            after = await store.catalog(ref, refresh=True)
        except StoreError as exc:
            raise HTTPException(
                409, f"{ref!r} does not compile, so it cannot serve: {exc}"
            ) from None
        try:
            before = await store.catalog(current, refresh=True)
        except StoreError:
            before = None
    report = impact.check(after, await controller.saved_queries(), before)
    if not report.ok and not force:
        return {"moved": False, "default": current, "impact": asdict(report)}
    await ref_rows.set_default(ref)
    state.reloaded(request.app)
    return {"moved": True, "default": ref, "impact": asdict(report)}


@router.delete("/refs/{ref}")
async def delete_ref(ref: str, request: Request, confirm: bool = False) -> dict:
    """Without `confirm`, what uses the ref; with it, delete it.

    Refused for the default ("make another ref the default first"), for `main`, which the store
    never deletes, and while a build is writing it. Under the ref's lock: chats on it move to the
    default and its row goes (one transaction), then its editor chats -- a turn still streaming
    is stopped first -- and the store ref and its draft.
    """
    controller.named(ref)
    runner = request.app.state.jobs
    async with controller.store() as store:
        await store.rev(ref)
        default = await store.resolve("")
        if ref == default:
            raise HTTPException(
                409, f"{ref!r} is the default ref; make another ref the default first"
            )
        if ref == ref_rows.MAIN:
            raise HTTPException(
                409, f"{ref_rows.MAIN!r} is the store's own ref and is never deleted"
            )
        if runner.busy and runner.job and runner.job.ref == ref:
            raise HTTPException(409, f"a build is writing {ref!r}; wait for it to finish")
        found = await controller.uses(ref, is_default=False)
        if not confirm:
            return {"ref": ref, "deleted": False, "uses": found}
        async with refs.held(ref):
            await ref_rows.delete(ref)
            # Its MCP connection goes now: a client holding the token is refused at its next call.
            await mcp_controller.revoke(request.app.state.mcp, ref)
            for chat_id in await transcript.editor_chats(ref):
                if cancel := request.app.state.cancels.get(chat_id):
                    cancel.set()
                await transcript.delete_chat(chat_id)
                await transcript.forget_checkpoints(chat_id)
            await workspace.forget(store, ref)
    state.reloaded(request.app)
    return {"ref": ref, "deleted": True, "uses": found}


@router.get("/refs/{ref}/selectable")
async def selectable(ref: str) -> dict:
    """What a new ref may copy from this one, by warehouse, for the new-ref picker. Each entity
    carries `needs`: every entity it names, transitively, so ticking what is needed is a union
    and the closure rule stays `definitions.named_by`, asked here and in `refs.select` alike."""
    async with controller.store() as store:
        source = await controller.resolved(store, ref)
        defined, _ = definitions.read(await store.files(source))
    labels = {w.key: w.label for w in await warehouses.listed()}
    direct = {name: definitions.named_by(entity) & set(defined) for name, entity in defined.items()}
    grouped: dict[str, list[dict]] = {}
    for name in sorted(defined):
        needs, pending = set(), list(direct[name])
        while pending:
            if (next_ := pending.pop()) not in needs and next_ != name:
                needs.add(next_)
                pending += direct[next_]
        grouped.setdefault(definitions.warehouse_of(name), []).append(
            {"name": name, "kind": defined[name].kind, "needs": sorted(needs)}
        )
    return {
        "ref": source,
        "warehouses": [
            {"key": key, "label": labels.get(key, key), "entities": entities}
            for key, entities in sorted(grouped.items())
            if key in labels
        ],
    }


@router.get("/refs/{ref}/rejected")
async def rejected(ref: str) -> dict:
    """A model Cube refused, kept at its check ref for reading: its files and Cube's error.

    The one route that reads a throwaway ref, and only a `check-` one: a build keeps the model
    it could not install there (`publish.install`), and its failure message names the ref.
    Read-only by construction; nothing edits a throwaway.
    """
    if not (hidden(ref) and ref.startswith("check-")):
        raise HTTPException(404, f"no rejected model at {ref!r}")
    try:
        async with await open_store() as store:
            files = await store.files(ref)
            validation = await publish.check(ref=ref, members=False)
    except StoreError as exc:
        raise HTTPException(404 if exc.missing else 502, str(exc)) from None
    return {
        "ref": ref,
        "files": files,
        "compiled": validation.compiled,
        "compile_error": validation.compile_error,
    }


@router.post("/refs/{ref}/save")
async def save_ref(ref: str, body: SaveRef, request: Request) -> dict:
    """Save the ref's draft: `stage`, a compile on a check ref, the impact on the saved queries
    bound to this ref, then the whole draft in one store request. This is the deploy.

    200 with `ok: false` when Cube refuses the model or it newly breaks saved queries (`force`
    is **Save anyway**). 409 when the ref moved under the draft or someone else is saving it.
    """
    controller.named(ref)
    async with controller.store() as store:
        verdict = await workspace.save(
            store, ref, saved=await controller.saved_for(store, ref), force=body.force
        )
    if verdict.kind and verdict.kind not in ("rejected", "broken"):
        raise HTTPException(STATUS[verdict.kind], verdict.reason)
    if verdict.saved:
        state.reloaded(request.app)
    return {
        "ref": ref,
        "ok": verdict.ok,
        "kind": verdict.kind,
        "reason": verdict.reason,
        "saved": verdict.saved,
        "rev": verdict.rev,
        "errors": verdict.errors,
        "warnings": verdict.warnings,
        "compiled": verdict.compiled,
        "compile_error": verdict.compile_error,
        "member_errors": verdict.member_errors,
        "impact": verdict.broken and asdict(verdict.broken),
    }


# --- files --------------------------------------------------------------------


@router.get("/files")
async def list_files(ref: str) -> dict:
    """Every model file the editor may open on this ref, and what the draft has done to them.

    Reads the ref into its draft if it has never been opened here. `dirty` and `deleted` are the
    draft against its origin, computed on this side rather than in the browser. `stale` is a
    dirty draft whose ref has moved since it was read, which Save will refuse.
    """
    controller.named(ref)
    async with controller.store() as store:
        await workspace.ensure(store, ref)
        current = await store.rev(ref)
    pending = drafts.changes(ref)
    origin = drafts.origin_at(ref)
    return {
        "ref": ref,
        "editable": True,
        "files": sorted(path for path in drafts.files(ref) if workspace.resolve(path)[0]),
        "dirty": sorted(pending.write),
        "deleted": sorted(pending.delete),
        "rev": origin.rev if origin else 0,
        "stale": bool(pending.dirty and origin and origin.rev != current),
    }


@router.get("/files/{path:path}")
async def read_file(path: str, ref: str) -> dict:
    """One model file as the draft holds it — including edits not yet saved."""
    controller.named(ref)
    relative, refused = workspace.resolve(path)
    if not relative:
        raise HTTPException(400, refused)
    async with controller.store() as store:
        await workspace.ensure(store, ref)
    text = drafts.read(ref, relative)
    if text is None:
        raise HTTPException(404, f"no model file at {relative!r} on {ref!r}")
    return {"path": relative, "ref": ref, "text": text}


@router.put("/files/{path:path}")
async def save_file(path: str, body: FileBody) -> dict:
    """Write one file into the ref's draft. Reaches no deployment and compiles nothing.

    Refused on a path Cube would ignore — the rule a save enforces, run here so a file that could
    never land cannot be typed into a draft either. 409 while the ref is being saved.
    """
    controller.named(body.ref)
    relative, refused = workspace.resolve(path)
    if not relative:
        raise HTTPException(400, refused)
    async with controller.store() as store:
        await workspace.ensure(store, body.ref)
        async with refs.held(body.ref):
            drafts.save(body.ref, relative, body.text)
    return {"ref": body.ref, "path": relative, "dirty": sorted(drafts.changes(body.ref).write)}


@router.delete("/files/{path:path}")
async def delete_file(path: str, ref: str) -> dict:
    """Drop one file from the ref's draft. 404 when it was not there to drop."""
    controller.named(ref)
    relative, refused = workspace.resolve(path)
    if not relative:
        raise HTTPException(400, refused)
    async with controller.store() as store:
        await workspace.ensure(store, ref)
        async with refs.held(ref):
            removed = drafts.remove(ref, relative)
    if not removed:
        raise HTTPException(404, f"no model file at {relative!r} on {ref!r}")
    return {"ref": ref, "path": relative, "deleted": sorted(drafts.changes(ref).delete)}


@router.post("/discard")
async def discard_draft(body: Draft) -> dict:
    """Put the draft back to what the store last handed over — one file, or all of it."""
    controller.named(body.ref)
    relative = None
    if body.path:
        relative, refused = workspace.resolve(body.path)
        if not relative:
            raise HTTPException(400, refused)
    async with controller.store():
        async with refs.held(body.ref):
            drafts.discard(body.ref, relative)
    return await list_files(body.ref)


@router.post("/check")
async def check_changes(body: Draft) -> dict:
    """The editor's Validate: would Cube accept this draft, and what would it newly break?
    Nothing is saved and no check ref is left behind.

    **Answers 200 for a model the gate or Cube refuses**, and for one that breaks saved queries:
    that is the answer to the question. A clean draft validates the ref as it is stored.
    """
    controller.named(body.ref)
    async with controller.store() as store:
        verdict = await workspace.validate(
            store, body.ref, saved=await controller.saved_for(store, body.ref)
        )
    if verdict.kind and verdict.kind not in ("rejected", "broken"):
        raise HTTPException(STATUS[verdict.kind], verdict.reason)
    return {
        "ref": body.ref,
        "ok": verdict.ok,
        "errors": verdict.errors,
        "warnings": verdict.warnings,
        "compiled": verdict.compiled,
        "compile_error": verdict.compile_error,
        "member_errors": verdict.member_errors,
        "impact": verdict.broken and asdict(verdict.broken),
    }


# --- the editor chat -----------------------------------------------------------


@router.post("/chats")
async def create_edit_chat(body: Message) -> dict:
    """An editor chat, pinned to one ref for its life. 410 for a ref the store no longer has."""
    ref = controller.named(body.ref)
    async with controller.store() as store:
        try:
            await store.rev(ref)
        except StoreError as exc:
            if exc.missing:
                raise HTTPException(410, f"the ref {ref!r} was deleted") from None
            raise
    chat = await transcript.create(f"Editing {ref}", "model", ref)
    return {"id": chat.id, "title": chat.title, "ref": ref}


@router.post("/chats/{chat_id}/messages")
async def send_edit_message(chat_id: str, body: Question, request: Request) -> StreamingResponse:
    chat = await transcript.get(chat_id)
    if chat is None or chat.kind != "model":
        raise HTTPException(404, f"no model chat {chat_id!r}")

    return turn_stream(
        request,
        chat_id,
        lambda cancel: stream_edit_turn(
            chat_id,
            body.question,
            request.app.state.saver,
            cancel,
            prepared=runner.prepared_queries(),
        ),
    )
