import re
from dataclasses import dataclass, field

from ..definitions import Definition, alias_fits, path_of, read, warehouse_of
from ..modelgen.decide import IDENTIFIER, SQL_WORDS

# What may change on something the ref already has. `public` is deliberately absent: hiding a
# member leaves the queryable surface exactly as a deletion does, and a tile naming it breaks the
# same way.
DOC_FIELDS = frozenset({"description", "title", "meta", "format"})

# Cube body keys holding named things. Everything else in a body is compared whole.
COLLECTIONS = ("measures", "dimensions", "segments", "joins", "hierarchies", "pre_aggregations")

KEYWORDS = SQL_WORDS | frozenset(
    {
        "AND",
        "OR",
        "NOT",
        "NULL",
        "IS",
        "IN",
        "LIKE",
        "BETWEEN",
        "DISTINCT",
        "INTERVAL",
        "TRUE",
        "FALSE",
        "ON",
        "OVER",
        "FILTER",
    }
)
"""A superset of `decide.SQL_WORDS`: that set gates what the model may emit and is deliberately
tight, while this one only suppresses false warnings on hand-written SQL."""

# `{CUBE}.col`, `{CUBE}."Order Total"` or `{CUBE}.\`order\``: one qualified column each.
# `{CUBE}.col`, `{other_cube}.col`, and a bare `{member}` or `{cube.member}`: Cube resolves
# every braced reference itself, so none of them is a column left for the database to guess.
QUALIFIED = re.compile(
    r"\{[A-Za-z_][\w.]*\}(?:\s*\.\s*(?:" + IDENTIFIER + r'|"(?:[^"]|"")+"|`(?:[^`]|``)+`))?'
)
CALL = re.compile(IDENTIFIER + r"\s*\(")


@dataclass
class EditResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_message(self) -> str:
        parts = []
        if self.errors:
            parts.append("EDIT REJECTED:\n" + "\n".join(f"- {error}" for error in self.errors))
        if self.warnings:
            parts.append("Warnings:\n" + "\n".join(f"- {warning}" for warning in self.warnings))
        return "\n\n".join(parts)


def shape_errors(entity: Definition, entities: dict[str, Definition]) -> list[str]:
    # What Cube would refuse, checked here so it is refused before the write instead.
    if entity.kind != "view":
        return []
    problems = []
    cubes = entity.body.get("cubes")
    if not isinstance(cubes, list) or not cubes:
        return [f"view {entity.name!r}: needs a `cubes:` list saying what it exposes"]
    for entry in cubes:
        if not isinstance(entry, dict) or not isinstance(entry.get("join_path"), str):
            problems.append(f"view {entity.name!r}: every `cubes:` entry needs a `join_path`")
            continue
        if "includes" not in entry:
            problems.append(f"view {entity.name!r}: `{entry['join_path']}` has no `includes`")
        root = entry["join_path"].split(".")[0]
        if root not in entities:
            problems.append(
                f"view {entity.name!r}: join_path starts at {root!r}, which is not a cube "
                "in this model"
            )
        elif entities[root].kind != "cube":
            problems.append(f"view {entity.name!r}: join_path starts at {root!r}, which is a view")
    return problems


# --- tier 2: what this edit is allowed to have changed ------------------------


def frozen_violations(was: Definition, now: Definition) -> list[str]:
    # Cubes are append-only: what the ref carries keeps its name and structure, documentation does
    # not count as structure, and anything genuinely new is welcome. Compared as a union rather
    # than by walking what the ref had, so a member that gains `public: false` is caught too.
    editable = ", ".join(sorted(DOC_FIELDS))
    problems = []
    for key in sorted(set(was.body) | set(now.body)):
        if key in DOC_FIELDS:
            continue
        if key not in COLLECTIONS:
            if key not in now.body:
                problems.append(f"{was.name}: `{key}` was removed — a cube's structure is fixed")
            elif key not in was.body:
                problems.append(
                    f"{was.name}: `{key}` was added — a cube's structure is fixed, and only "
                    f"{editable} may be set on one that already exists"
                )
            elif now.body[key] != was.body[key]:
                problems.append(
                    f"{was.name}: `{key}` changed from {was.body[key]!r} to "
                    f"{now.body[key]!r} — a cube's structure is fixed, so add rather than alter"
                )
            continue

        current = now.collection(key)
        for member, body in was.collection(key).items():
            target = current.get(member)
            if target is None:
                problems.append(
                    f"{was.name}: the join to {member!r} was removed — every view built on "
                    "that path depends on it"
                    if key == "joins"
                    else f"{was.name}.{member} was removed — a member the ref carries is frozen, "
                    "because a dashboard tile may name it"
                )
                continue
            for name in sorted(set(body) | set(target)):
                if name in DOC_FIELDS or body.get(name) == target.get(name):
                    continue
                verb = "was added" if name not in body else "changed"
                problems.append(
                    f"{was.name}.{member}: `{name}` {verb} — only {editable} may be edited "
                    "on a member that already exists"
                )
    return problems


def unqualified_columns(expression: str) -> set[str]:
    # Cube qualifies a `sql:` that is precisely one identifier and passes anything longer
    # through verbatim, so every column inside an expression needs `{CUBE}.`.
    text = expression.strip()
    if re.fullmatch(IDENTIFIER, text):
        return set()
    # Blank out everything that is not a bare column — string literals, already-qualified
    # references, function names — so what is left to find is columns.
    masked = re.sub(r"'[^']*'", " ", text)
    masked = QUALIFIED.sub(" ", masked)
    # A quoted identifier left over is unqualified, and is one column however many words.
    quoted = {name for name in re.findall(r'"((?:[^"]|"")+)"', masked)}
    masked = re.sub(r'"(?:[^"]|"")+"', " ", masked)
    masked = CALL.sub("(", masked)
    return quoted | {
        word for word in re.findall(IDENTIFIER, masked) if word.upper() not in KEYWORDS
    }


def warehouse_errors(
    entity: Definition, keys: set[str], removed: set[str], per_file: dict[str, int]
) -> list[str]:
    """Where an entity may live and what it may reach, given the warehouses that exist.

    Asked only of entities in a path the edit changed, so a file a ref already holds never
    blocks an edit to another."""
    key = warehouse_of(entity.name)
    if key in removed:
        return [
            f"warehouse {key!r} was removed; delete these files ({entity.file}) rather than "
            "editing them"
        ]
    if key not in keys:
        known = ", ".join(sorted(keys)) or "none yet"
        return [
            f"{entity.name!r} does not start with a warehouse's key — every name is "
            f"<key>_<name>, and the keys are: {known}"
        ]
    problems = []
    expected = path_of(entity.kind, entity.name)
    if entity.file != expected:
        problems.append(f"{entity.name!r} is in {entity.file}; it belongs at {expected}")
    elif per_file[entity.file] > 1:
        problems.append(f"{entity.file} holds more than one entity — one per file")

    if entity.kind == "cube":
        if entity.body.get("data_source") != key:
            problems.append(f"cube {entity.name!r} needs `data_source: {key}`")
        for target in entity.collection("joins"):
            if warehouse_of(target) != key:
                problems.append(
                    f"cube {entity.name!r} joins {target!r}, in another warehouse — Cube cannot "
                    "join across warehouses"
                )
    else:
        for entry in entity.body.get("cubes") or []:
            path = entry.get("join_path") if isinstance(entry, dict) else None
            if not isinstance(path, str):
                continue
            if other := sorted({warehouse_of(part) for part in path.split(".")} - {key}):
                problems.append(
                    f"view {entity.name!r} draws on warehouse {', '.join(other)} through "
                    f"{path!r} — a view draws from its own warehouse only"
                )

    alias = entity.body.get("sql_alias") or entity.name
    for collection in ("dimensions", "measures", "segments"):
        for member in entity.collection(collection):
            if not alias_fits(str(alias), member):
                problems.append(
                    f"{entity.name}.{member}: the name is too long for the database's aliases — "
                    "shorten it, or give the cube a short `sql_alias`"
                )
    return problems


def check(
    base: dict[str, str],
    proposed: dict[str, str],
    keys: set[str],
    removed: set[str] = frozenset(),
) -> EditResult:
    # Tiers 1-2. `base` is the ref's model as the draft read it, `proposed` the whole model as
    # it would be written, both as relative path -> YAML text. A member the ref carries is
    # frozen because a tile or a dashboard tile may name it. `keys` are the warehouses that
    # exist and `removed` those whose files must go.
    entities, errors = read(proposed)
    if errors:
        # Comparing a model that does not parse produces noise, not findings.
        return EditResult(ok=False, errors=errors)

    changed = {path for path in set(base) | set(proposed) if base.get(path) != proposed.get(path)}
    per_file: dict[str, int] = {}
    for entity in entities.values():
        per_file[entity.file] = per_file.get(entity.file, 0) + 1

    warnings: list[str] = []
    before, base_errors = read(base)
    if base_errors:
        # The deployed model is what the edit is compared with, and nothing guarantees it parses.
        # Check what parsed and say so.
        warnings.append(
            f"the deployed model does not fully parse ({base_errors[0]}), so some members could "
            "not be checked for removal"
        )

    for name, was in before.items():
        if was.kind != "cube":
            continue
        now = entities.get(name)
        if now is None:
            errors.append(
                f"cube {name!r} was removed — cubes are append-only, and everything built on "
                "this one would break with it"
            )
        elif now.kind != was.kind:
            errors.append(f"{name!r} was a cube and is a view here")
        else:
            errors += frozen_violations(was, now)

    # After the diff, not before it. Deleting a cube also orphans every view built on it, and
    # leading with the view's broken join_path sends someone to fix the wrong file.
    for entity in entities.values():
        errors += shape_errors(entity, entities)

    # Last: a cube renamed is reported as the removal it is, not as a name in the wrong file.
    for entity in entities.values():
        if entity.file in changed:
            errors += warehouse_errors(entity, keys, removed, per_file)

    for name, now in entities.items():
        if now.kind != "cube":
            continue
        was = before.get(name)
        for key in ("measures", "dimensions"):
            existing = was.collection(key) if was else {}
            for member, body in now.collection(key).items():
                sql = body.get("sql")
                if member in existing or not isinstance(sql, str):
                    continue
                if bare := unqualified_columns(sql):
                    warnings.append(
                        f"{name}.{member}: {', '.join(sorted(bare))} "
                        f"{'are' if len(bare) > 1 else 'is'} unqualified in `sql` — write "
                        "{CUBE}.column, or the database sees an ambiguous reference as soon "
                        "as a join brings in another table with that name"
                    )
    return EditResult(ok=not errors, errors=errors, warnings=warnings)
