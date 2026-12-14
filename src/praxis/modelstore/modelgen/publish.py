import asyncio
from copy import deepcopy

import yaml

from .. import definitions
from ..client import Bound, ModelStore, StoreError, open_store
from ..editing import drafts, refs
from ..editing.refs import Validation
from ..schema import CubeQuery
from .build import Naming
from .decide import CubeDecision, Enrichment, MeasureDecision, ViewDecision, exposed_members

COMPILE_TIMEOUT_S = 90.0

# A filter value nothing can equal, so an executed probe aggregates almost no rows.
NO_MATCH = "__praxis_probe_no_match__"


__all__ = ["Validation", "build_files", "check", "install"]


# --- decisions to YAML ------------------------------------------------------


def dump(document: dict) -> str:
    # sort_keys=False keeps member order stable across regenerations.
    return yaml.safe_dump(document, sort_keys=False, default_flow_style=False, width=100)


def measure_body(decision: MeasureDecision, naming: Naming) -> dict:
    body: dict = {"name": decision.name, "type": decision.aggregation}
    # An expression arrives from `validate_cube` already qualified and quoted, since Cube passes
    # multi-column SQL through verbatim; a bare column is qualified and quoted here.
    body["sql"] = decision.expression or naming.column(decision.column)
    if decision.description:
        body["description"] = decision.description
    if decision.ai_context:
        body["meta"] = {"ai_context": decision.ai_context}
    return body


def apply_cube(body: dict, decision: CubeDecision | None, naming: Naming) -> dict:
    if decision is None:
        return body
    if decision.description:
        body["description"] = decision.description

    # Documentation is keyed by column, so it is found through the member each column became.
    docs = {naming.member(member.name): member for member in decision.members}
    for dimension in body.get("dimensions", []):
        doc = docs.get(dimension["name"])
        if not doc:
            continue
        if doc.description:
            dimension["description"] = doc.description
        if doc.ai_context:
            dimension["meta"] = {"ai_context": doc.ai_context}

    # A measure named after its own column supersedes that dimension: Cube rejects two members
    # with one name, compared as emitted. The primary key is exempt.
    taken = {measure.name for measure in decision.measures}
    body["dimensions"] = [
        dimension
        for dimension in body.get("dimensions", [])
        if dimension["name"] not in taken or dimension.get("primary_key")
    ]

    existing = {measure["name"] for measure in body.get("measures", [])}
    for measure in decision.measures:
        if measure.name not in existing:
            body["measures"].append(measure_body(measure, naming))
    return body


def view_body(view: ViewDecision) -> dict:
    """A view as `decide.validate_views` emitted it. Never `prefix`: a clash is an explicit
    alias, so every exposed name is visible in the file."""
    body: dict = {"name": view.name, "sql_alias": definitions.sql_alias_of(view.name, "view")}
    if view.description:
        body["description"] = view.description
    if view.ai_context:
        body["meta"] = {"ai_context": view.ai_context}
    aliases = {(path, member): alias for path, member, _, alias in exposed_members(view) if alias}
    body["cubes"] = [
        {
            "join_path": entry.join_path,
            "includes": [
                {"name": member, "alias": aliases[(entry.join_path, member)]}
                if (entry.join_path, member) in aliases
                else member
                for member in entry.includes
            ],
        }
        for entry in view.cubes
    ]
    if view.folders:
        body["folders"] = [
            {"name": folder.name, "includes": folder.includes} for folder in view.folders
        ]
    return body


def build_files(
    bodies: dict[str, dict], naming: Naming, enrichment: Enrichment | None = None
) -> dict[str, str]:
    """One warehouse's model, one entity per file under its key's folders. Without an
    enrichment this is the deterministic model."""
    files = {
        definitions.path_of("cube", body["name"]): dump(
            {
                "cubes": [
                    apply_cube(deepcopy(body), enrichment and enrichment.cubes.get(table), naming)
                ]
            }
        )
        for table, body in bodies.items()
    }
    for view in enrichment.views if enrichment else []:
        files[definitions.path_of("view", view.name)] = dump({"views": [view_body(view)]})
    return files


def scoped(current: dict[str, str], key: str, files: dict[str, str]) -> dict[str, str]:
    """`current` with warehouse `key`'s folders replaced by `files`, every other path kept."""
    folders = (f"cubes/{key}/", f"views/{key}/")
    return {
        **{path: text for path, text in current.items() if not path.startswith(folders)},
        **files,
    }


# --- getting it in front of Cube --------------------------------------------


async def install(
    files: dict[str, str],
    *,
    scope: str,
    ref: str,
    members: bool = True,
    every_measure: bool = False,
    enrichment: Enrichment | None = None,
) -> Validation:
    """Replace warehouse `scope`'s folders on `ref` with `files`, keeping every other path the
    ref holds, through `refs.deploy`: compiled and probed on a check ref first, and deployed only if
    Cube compiles it.

    Member errors are not fatal, so compilation alone decides whether this lands: a model that
    compiles with fewer measures beats one that breaks at query time. A model Cube refuses is
    kept at its check ref, read-only, and `rejected_at` names it.

    A build waits for the ref's lock rather than being refused. Afterwards each draft of the ref
    has the key's folders replaced with what was deployed; its rev is re-stamped only if it was the
    ref's rev just before, so a draft that had fallen behind stays stale, and unsaved edits in
    other warehouses' folders are kept.
    """

    async def probed(_store: ModelStore, at: str) -> Validation:
        return await check(
            every_measure=every_measure,
            members=members,
            enrichment=enrichment,
            scope=scope,
            ref=at,
        )

    async with await open_store() as store:
        # The rev the other warehouses' files were read at: a deploy landing meanwhile is refused
        # rather than overwritten with what was read before it.
        try:
            was = await store.rev(ref)
            current = await store.files(ref)
        except StoreError as exc:
            if not exc.missing:
                raise
            was, current = 0, {}

        def follow(rev: int) -> None:
            if drafts.exists(ref):
                drafts.replace_scope(ref, scope, files, rev, was=was)

        landed = await refs.deploy(
            store,
            ref,
            scoped(current, scope, files),
            if_rev=was,
            check=probed,
            keep_rejected=True,
            after=follow,
            wait=True,
        )
    if landed.kind == "changed":
        raise Moved(
            f"{ref!r} was deployed while this build ran, so nothing was installed — run it again"
        )
    return landed.validation


class Moved(RuntimeError):
    """The target ref was deployed by someone else between reading it and installing."""


async def check(
    timeout: float = COMPILE_TIMEOUT_S,
    every_measure: bool = False,
    members: bool = True,
    enrichment: Enrichment | None = None,
    scope: str = "",
    *,
    ref: str,
) -> Validation:
    # Compile errors from /v1/meta, then queries through /v1/sql. Members are probed only for
    # warehouse `scope` when one is given: the others were checked when they were built, and a
    # build should not fail on a member it did not write.
    try:
        validation = Validation()

        async with await open_store() as opened:
            cube = opened.at(ref)
            # Startup races look like errors too, so the session retries anything but a genuine
            # compile error, which it raises rather than waiting out the deadline.
            catalog = await cube.wait_until_compiled(timeout=timeout)

            validation.compiled = True
            validation.entities = [entity.name for entity in catalog.entities]
            if not members:
                return validation

            # (member, context, executed, query). Compile probes come first, so when a measure
            # fails both ways the plain compile error is the one reported.
            probes: list[tuple[str, str, bool, dict]] = []
            mine = [
                entity
                for entity in catalog.entities
                if not scope or definitions.warehouse_of(entity.name) == scope
            ]
            for entity in mine:
                measures = [member.id for member in entity.members if member.kind == "measure"]
                # The names meta reports, rather than assuming `<entity>.count` exists: a cube
                # always has one, a view only if it includes one.
                if every_measure:
                    chosen = measures
                else:
                    smoke = next((name for name in measures if name.endswith(".count")), None)
                    chosen = [smoke or measures[0]] if measures else []
                probes += [(name, "", False, {"measures": [name], "limit": 1}) for name in chosen]

            if every_measure and enrichment:
                # Which underlying cube each exposed view member came from, so a measure can be
                # paired with a dimension that forces Cube to join.
                origins = {
                    view.name: {name: path for path, _, name, _ in exposed_members(view)}
                    for view in enrichment.views
                }
                for entity in mine:
                    paths = origins.get(entity.name)
                    if not paths:
                        continue
                    # A string dimension, so the impossible filter below cannot fail on a cast.
                    elsewhere = {
                        paths.get(member.id.split(".", 1)[-1]): member.id
                        for member in entity.members
                        if member.kind == "dimension" and member.type == "string"
                    }
                    measures_here = (
                        member.id for member in entity.members if member.kind == "measure"
                    )
                    for measure in measures_here:
                        home = paths.get(measure.split(".", 1)[-1])
                        partner = next(
                            (
                                dimension
                                for path, dimension in elsewhere.items()
                                if path not in (None, home)
                            ),
                            None,
                        )
                        if partner:
                            probes.append(
                                (
                                    measure,
                                    f"joined with {partner}: ",
                                    True,
                                    {
                                        "measures": [measure],
                                        "dimensions": [partner],
                                        # References are resolved while planning, so a filter
                                        # nothing can match still catches an ambiguous one.
                                        "filters": [
                                            {
                                                "member": partner,
                                                "operator": "equals",
                                                "values": [NO_MATCH],
                                            }
                                        ],
                                        "limit": 1,
                                    },
                                )
                            )

            results = await asyncio.gather(*(_probe(cube, *probe) for probe in probes))
        for member, context, error in results:
            if error and member not in validation.member_errors:
                validation.member_errors[member] = context + error
        return validation
    except StoreError as exc:
        validation.compile_error = str(exc)
        return validation


async def _probe(
    cube: Bound, member: str, context: str, executed: bool, query: dict
) -> tuple[str, str, str]:
    # A compile probe reports Cube's refusal; an executed one is how an ambiguous column
    # reference surfaces at all.
    try:
        parsed = CubeQuery.model_validate(query)
        if executed:
            await cube.load(parsed)
        else:
            compiled = await cube.compile(parsed)
            if not compiled.ok:
                return member, context, (compiled.error or "")[:300]
        return member, context, ""
    except StoreError as exc:
        return member, context, str(exc)[:300]
