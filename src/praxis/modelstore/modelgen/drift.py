"""What has changed in a warehouse since its model was written, and the files that add what is new.

Both are pure functions of a ref's model files and what `read` cached, so the warehouse page
can ask as often as it likes and nothing is sent to the warehouse or Cube to answer.

**The model's files are compared, not the build that wrote them.** A cube someone extended by
hand is still read off its YAML: its `sql_table` says which table it reads and each `{CUBE}.`
reference in it says which column. A cube defined by a `sql:` query has no one table to compare
and is listed as such rather than guessed at.

**Adding never rewrites.** A new table becomes a new cube file, as the build would have emitted
it; a new column is appended to its cube's `dimensions`, round-trip, so comments and hand edits
in the file survive. What disappeared is reported with everything that names it, because what
to do about a dropped column (remove the member, point it elsewhere) is a judgment and cubes are
append-only besides.
"""

import io
import re
from dataclasses import dataclass, field

from ruamel.yaml import YAML

from .. import definitions
from .build import Naming, cube
from .publish import dump
from .warehouse import Schema, Table

# One identifier in SQL: double-quoted, backticked or bare.
_IDENT = r'"(?:[^"]|"")+"|`(?:[^`]|``)+`|[A-Za-z_][A-Za-z0-9_$]*'
_COLUMN_REF = re.compile(r"\{CUBE\}\.(" + _IDENT + ")")
_PARTS = re.compile(_IDENT)


def _unquote(ident: str) -> tuple[str, bool]:
    """The identifier and whether it was quoted. A quoted name is exact; a bare one is folded by
    the database, so it is matched without regard to case."""
    if ident[0] in '"`':
        mark = ident[0]
        return ident[1:-1].replace(mark * 2, mark), True
    return ident, False


@dataclass
class Found:
    """A name the model uses, as the warehouse may or may not still have it."""

    name: str
    exact: bool

    def matches(self, other: str) -> bool:
        return self.name == other if self.exact else self.name.lower() == other.lower()


def table_of(body: dict, driver: str) -> tuple[str, str] | None:
    """The `(schema, table)` a cube reads, or None when it reads a query."""
    raw = body.get("sql_table")
    if not isinstance(raw, str):
        return None
    parts = [_unquote(part)[0] for part in _PARTS.findall(raw)]
    if len(parts) == 1:
        return definitions.DEFAULT_SCHEMA.get(driver, "public"), parts[0]
    if len(parts) >= 2:
        return parts[-2], parts[-1]
    return None


def columns_in(text: str) -> list[Found]:
    return [Found(*_unquote(ident)) for ident in _COLUMN_REF.findall(text)]


def _member_columns(member: dict) -> list[Found]:
    """The columns a member reads. A bare single identifier is one: Cube qualifies it."""
    sql = member.get("sql")
    if not isinstance(sql, str):
        return []
    if definitions.IDENT.match(sql.strip()):
        return [Found(sql.strip(), False)]
    return columns_in(sql)


def _strings(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [text for value in node.values() for text in _strings(value)]
    if isinstance(node, list):
        return [text for item in node for text in _strings(item)]
    return []


def _queried(query: dict) -> set[str]:
    """Every `entity.member` a saved query names, wherever it names it."""
    # `orders.created_at.month` names `orders.created_at`.
    return {
        ".".join(parts[:2])
        for text in _strings(query)
        if len(parts := text.split(".")) >= 2 and all(definitions.IDENT.match(p) for p in parts[:2])
    }


@dataclass
class Gone:
    """Something the model reads that the warehouse no longer has."""

    cube: str
    table: str
    # The member reading the column; blank when only a join or key reads it, or for a table.
    member: str = ""
    column: str = ""
    # What names it: views and cubes on this ref, then saved queries.
    used_by: list[str] = field(default_factory=list)


@dataclass
class Retyped:
    cube: str
    member: str
    column: str
    was: str
    now: str


@dataclass
class NewTable:
    schema: str
    table: str
    cube: str
    columns: int


@dataclass
class NewColumn:
    cube: str
    table: str
    column: str
    member: str
    type: str


@dataclass
class Drift:
    new_tables: list[NewTable] = field(default_factory=list)
    new_columns: list[NewColumn] = field(default_factory=list)
    missing_tables: list[Gone] = field(default_factory=list)
    missing_columns: list[Gone] = field(default_factory=list)
    retyped: list[Retyped] = field(default_factory=list)
    # Cubes reading a `sql:` query, which have no one table to compare.
    unread: list[str] = field(default_factory=list)
    # Schemas the model reads that the last read did not return.
    unread_schemas: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (
            self.new_tables
            or self.new_columns
            or self.missing_tables
            or self.missing_columns
            or self.retyped
        )


@dataclass
class _Modelled:
    """One of this warehouse's cubes and the table it reads."""

    name: str
    body: dict
    schema: str
    table: Table | None


def _modelled(
    entities: dict[str, definitions.Definition], schemas: dict[str, Schema], key: str, driver: str
) -> tuple[list[_Modelled], list[str]]:
    found, unread = [], []
    for name, entity in sorted(entities.items()):
        if entity.kind != "cube" or definitions.warehouse_of(name) != key:
            continue
        reads = table_of(entity.body, driver)
        if reads is None:
            unread.append(name)
            continue
        schema_name, table_name = reads
        schema = schemas.get(schema_name)
        table = None
        if schema is not None:
            table = next(
                (t for t in schema.tables if Found(table_name, True).matches(t.name)), None
            ) or next((t for t in schema.tables if t.name.lower() == table_name.lower()), None)
        found.append(_Modelled(name, entity.body, schema_name, table))
    return found, unread


def compare(
    files: dict[str, str],
    schemas: dict[str, Schema],
    *,
    key: str,
    driver: str,
    saved: list[dict] | None = None,
) -> Drift:
    """What differs between warehouse `key`'s cubes in `files` and the tables `schemas` holds.

    A new table is offered only from a schema the model already reads: a schema nobody picked is
    a choice someone made at build time, not drift. `saved` is the saved queries on the ref, in
    the shape `editing.impact` reads, so a dropped column says which tile or Agent it breaks.
    """
    entities, _ = definitions.read(files)
    modelled, unread = _modelled(entities, schemas, key, driver)
    drift = Drift(unread=unread)
    queried = [(entry, _queried(entry.get("query") or {})) for entry in saved or []]

    def used_by(cube_name: str, member: str = "") -> list[str]:
        names = []
        for name, entity in sorted(entities.items()):
            if name == cube_name or cube_name not in definitions.named_by(entity):
                continue
            if member and entity.kind == "view" and not _view_shows(entity, cube_name, member):
                continue
            if member and entity.kind == "cube":
                # A cube naming this one joins to it; only a reference to the member itself
                # breaks with the member.
                if f"{{{cube_name}.{member}}}" not in " ".join(_strings(entity.body)):
                    continue
            names.append(f"{entity.kind} {name}")
        for entry, members in queried:
            hit = (
                f"{cube_name}.{member}" in members
                if member
                else any(m.startswith(f"{cube_name}.") for m in members)
            )
            if hit:
                names.append(
                    f"{entry.get('kind', 'saved query')} {entry.get('title', '')}"
                    f" ({entry.get('where', '')})"
                )
        return names

    read_schemas = {m.schema for m in modelled}
    drift.unread_schemas = sorted(s for s in read_schemas if s not in schemas)

    for item in modelled:
        if item.schema not in schemas:
            continue
        if item.table is None:
            drift.missing_tables.append(
                Gone(
                    item.name,
                    f"{item.schema}.{table_of(item.body, driver)[1]}",
                    used_by=used_by(item.name),
                )
            )
            continue
        table = item.table
        referenced: list[Found] = []
        for kind in ("dimensions", "measures", "segments"):
            for member in item.body.get(kind) or []:
                if not isinstance(member, dict) or not isinstance(member.get("name"), str):
                    continue
                reads = _member_columns(member)
                referenced += reads
                for column in reads:
                    there = next((c for c in table.columns if column.matches(c.name)), None)
                    if there is None:
                        drift.missing_columns.append(
                            Gone(
                                item.name,
                                table.qualified,
                                member["name"],
                                column.name,
                                used_by(item.name, member["name"]),
                            )
                        )
                    elif (
                        kind == "dimensions"
                        and len(reads) == 1
                        and isinstance(member.get("type"), str)
                        and member["type"] != there.type
                        and not member.get("primary_key")
                    ):
                        drift.retyped.append(
                            Retyped(
                                item.name, member["name"], there.name, member["type"], there.type
                            )
                        )
        # A join reads columns too: a dropped foreign key breaks its join.
        for join in item.body.get("joins") or []:
            if not isinstance(join, dict):
                continue
            for column in columns_in(str(join.get("sql") or "")):
                referenced.append(column)
                if not any(column.matches(c.name) for c in table.columns):
                    drift.missing_columns.append(
                        Gone(
                            item.name,
                            table.qualified,
                            "",
                            column.name,
                            [f"join to {join.get('name', '?')}"],
                        )
                    )
        for column in table.columns:
            if any(found.matches(column.name) for found in referenced):
                continue
            drift.new_columns.append(
                NewColumn(
                    item.name,
                    table.qualified,
                    column.name,
                    definitions.member_name(column.name, driver),
                    column.type,
                )
            )

    covered = {(m.schema, m.table.name) for m in modelled if m.table is not None}
    for schema_name in sorted(read_schemas & set(schemas)):
        naming = Naming(key, driver, schema_name)
        for table in schemas[schema_name].tables:
            if (schema_name, table.name) in covered:
                continue
            drift.new_tables.append(
                NewTable(schema_name, table.name, naming.entity(table.name), len(table.columns))
            )
    return drift


def _view_shows(view: definitions.Definition, cube_name: str, member: str) -> bool:
    """Whether a view exposes `cube_name.member`: on a join path ending at the cube, included by
    name or by `*`, and not excluded."""
    for entry in view.body.get("cubes") or []:
        if not isinstance(entry, dict):
            continue
        path = entry.get("join_path")
        if not isinstance(path, str) or path.split(".")[-1] != cube_name:
            continue
        excludes = entry.get("excludes") or []
        if member in excludes:
            continue
        includes = entry.get("includes")
        if includes == "*":
            return True
        for item in includes or []:
            name = item.get("name") if isinstance(item, dict) else item
            if name == member:
                return True
    return False


@dataclass
class Added:
    """The files `additions` wrote, as a draft takes them, and what it could not add."""

    files: dict[str, str] = field(default_factory=dict)
    cubes: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def additions(
    files: dict[str, str],
    schemas: dict[str, Schema],
    *,
    key: str,
    driver: str,
    tables: list[str],
    columns: list[str],
) -> Added:
    """The files that add `tables` (`schema.table`) and `columns` (`cube.column`) to warehouse
    `key`'s model in `files`. Only what `compare` offers is added; anything else asked for is a
    note, so a stale page cannot add a column the warehouse no longer has.

    A new cube is the build's own (`build.cube`): a count, one dimension per column, and joins
    to the tables already modelled or added with it. A join *from* an existing cube to a new
    table is not added — that edits a cube someone may have shaped by hand, and is one sentence
    to the Model editor's chat.
    """
    drift = compare(files, schemas, key=key, driver=driver)
    entities, _ = definitions.read(files)
    out = Added()

    offered_tables = {f"{t.schema}.{t.table}": t for t in drift.new_tables}
    for asked in tables:
        if asked not in offered_tables:
            out.notes.append(f"{asked} is not a new table any more, so it was not added")
    chosen = [offered_tables[asked] for asked in tables if asked in offered_tables]

    for schema_name in sorted({t.schema for t in chosen}):
        naming = Naming(key, driver, schema_name)
        schema = schemas[schema_name]
        picked = {t.table for t in chosen if t.schema == schema_name}
        modelled = {table.name for table in schema.tables if naming.entity(table.name) in entities}
        # The tables a new cube may join to: the ones it is added with and the ones already
        # there. `build.cube` notes a key to anything else instead of joining it.
        reachable = Schema(tables=[t for t in schema.tables if t.name in picked | modelled])
        for table in reachable.tables:
            if table.name not in picked:
                continue
            notes: list[str] = []
            body = cube(table, reachable, naming, notes)
            if "joins" in body and not any(
                dimension.get("primary_key") for dimension in body.get("dimensions", [])
            ):
                notes.append(f"{table.name}: joins dropped, no primary key available")
                body.pop("joins")
            path = definitions.path_of("cube", body["name"])
            if path in files or body["name"] in entities:
                out.notes.append(f"{body['name']} already exists, so {table.name} was not added")
                continue
            out.files[path] = dump({"cubes": [body]})
            out.cubes.append(body["name"])
            out.notes += notes

    offered_columns = {f"{c.cube}.{c.column}": c for c in drift.new_columns}
    for asked in columns:
        if asked not in offered_columns:
            out.notes.append(f"{asked} is not a new column any more, so it was not added")
    by_cube: dict[str, list[NewColumn]] = {}
    for asked in columns:
        if asked in offered_columns:
            column = offered_columns[asked]
            by_cube.setdefault(column.cube, []).append(column)

    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 1_000_000
    for cube_name, new in sorted(by_cube.items()):
        entity = entities[cube_name]
        document = yaml.load(out.files.get(entity.file, files[entity.file]))
        body = next(c for c in document["cubes"] if c.get("name") == cube_name)
        taken = {
            member.get("name")
            for kind in ("dimensions", "measures", "segments")
            for member in body.get(kind) or []
            if isinstance(member, dict)
        }
        naming = Naming(key, driver, "")
        if body.get("dimensions") is None:
            body["dimensions"] = []
        for column in new:
            if column.member in taken:
                out.notes.append(
                    f"{cube_name} already has a member named {column.member}, so the column "
                    f"{column.column} was not added — give it another name in the Model editor"
                )
                continue
            body["dimensions"].append(
                {"name": column.member, "sql": naming.column(column.column), "type": column.type}
            )
            taken.add(column.member)
            out.columns.append(f"{cube_name}.{column.member}")
        buffer = io.StringIO()
        yaml.dump(document, buffer)
        out.files[entity.file] = buffer.getvalue()
    return out
