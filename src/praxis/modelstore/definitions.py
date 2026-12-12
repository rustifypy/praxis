import hashlib
import re
from dataclasses import dataclass

import yaml

# Anything else fails compilation for the whole model, not just the file.
TOP_LEVEL = ("cubes", "views", "view_groups")


@dataclass
class Definition:
    # `cube` or `view`.
    kind: str
    name: str
    file: str
    body: dict

    def collection(self, key: str) -> dict[str, dict]:
        return {
            item["name"]: item
            for item in self.body.get(key) or []
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        }


def parse(text: str, path: str) -> tuple[dict, list[str]]:
    try:
        document = yaml.safe_load(text)
        if document is None:
            return {}, []
        if not isinstance(document, dict):
            return {}, [f"{path}: a model file is a mapping with a `cubes` or `views` key"]
        if stray := sorted(key for key in document if key not in TOP_LEVEL):
            return {}, [
                f"{path}: unexpected top-level key {', '.join(stray)} — Cube allows only "
                f"{', '.join(TOP_LEVEL)} here, and one file it refuses takes the whole source "
                "to zero cubes"
            ]
        return document, []
    except yaml.YAMLError as exc:
        return {}, [f"{path}: not valid YAML — {str(exc).splitlines()[0]}"]


def read(files: dict[str, str]) -> tuple[dict[str, Definition], list[str]]:
    # Keyed by name and not by file: moving a cube between files is not a change to the model,
    # and deleting the file it was in is.
    entities: dict[str, Definition] = {}
    errors: list[str] = []
    for path in sorted(files):
        # The store hands over the whole model; Cube compiles
        # only the `*.yml`.
        if not path.endswith(".yml"):
            continue
        document, parsed = parse(files[path], path)
        errors += parsed
        for key, kind in (("cubes", "cube"), ("views", "view")):
            for body in document.get(key) or []:
                if not isinstance(body, dict) or not isinstance(body.get("name"), str):
                    errors.append(f"{path}: an entry under `{key}` has no name")
                    continue
                name = body["name"]
                if name in entities:
                    errors.append(
                        f"{name!r} is defined twice, in {entities[name].file} and {path} — "
                        "Cube refuses a model with two entities of one name"
                    )
                    continue
                entities[name] = Definition(kind=kind, name=name, file=path, body=body)
    return entities, errors


# `{CUBE}`, `{FILTER_PARAMS.…}` and the like are Cube's own; anything else in braces is an entity.
_REFERENCE = re.compile(r"\{([_a-zA-Z][_a-zA-Z0-9]*)(?:\.[^{}]*)?\}")
_CUBE_GLOBALS = frozenset(
    {"CUBE", "FILTER_PARAMS", "FILTER_GROUP", "SECURITY_CONTEXT", "SQL_UTILS", "COMPILE_CONTEXT"}
)


def named_by(entity: Definition) -> set[str]:
    """Every other entity this one cannot compile without: a join's target, each cube on a view's
    `join_path`, an `extends` parent, and any `{name}` or `{name.member}` in a SQL field. A name
    the model does not define is returned too; the caller intersects with what exists."""
    found = set(entity.collection("joins"))
    for entry in entity.body.get("cubes") or []:
        if isinstance(entry, dict) and isinstance(entry.get("join_path"), str):
            found |= set(entry["join_path"].split("."))
    pending: list = [entity.body]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            pending += item.values()
        elif isinstance(item, list):
            pending += item
        elif isinstance(item, str):
            found |= {m for m in _REFERENCE.findall(item) if m not in _CUBE_GLOBALS}
    if isinstance(extends := entity.body.get("extends"), str):
        found.add(extends.strip("{} "))
    found.discard(entity.name)
    return found


# --- names -----------------------------------------------------------------
#
# Every generated name is a pure function of the warehouse key and what introspection read, so a
# rebuild names everything the same way and nothing depends on build order. The key comes first
# and contains no `_`, which is what lets `warehouse_of` read it back off any name.

IDENT = re.compile(r"^[_a-zA-Z][_a-zA-Z0-9]*$")

# The schema a driver resolves an unqualified table in. A table there is named without it.
DEFAULT_SCHEMA = {
    "postgres": "public",
    "redshift": "public",
    "duckdb": "main",
    "mssql": "dbo",
    "trino": "default",
}

# The longest SQL alias each database accepts. Postgres truncates past 63 silently, and two
# truncated aliases are then one column.
ALIAS_LIMIT = {"bigquery": 300, "snowflake": 255, "mysql": 64, "databricks-jdbc": 255}
DEFAULT_ALIAS_LIMIT = 63

# `_quarter`: the longest suffix a time dimension's granularity adds to its alias.
GRANULARITY = len("_quarter")

# A member name that is not used raw is cut to this, then a hash: 63, less the 10-char entity
# alias and its `__`, less the longest granularity, less some slack.
MEMBER_LIMIT = 40

BACKTICK_DRIVERS = frozenset({"mysql", "bigquery", "databricks-jdbc"})


def _digest(raw: str, length: int) -> str:
    return hashlib.sha1(raw.encode()).hexdigest()[:length]


def sanitise(raw: str, limit: int = MEMBER_LIMIT) -> str:
    """`raw` as a lowercase identifier, with a hash of `raw` appended whenever that changed it —
    so `Orders` and `orders` never become one name, and two files never meet on a
    case-insensitive disk."""
    if IDENT.match(raw) and raw == raw.lower() and len(raw) <= limit:
        return raw
    cleaned = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_") or "x"
    if cleaned[0].isdigit():
        cleaned = f"x_{cleaned}"
    return f"{cleaned[: limit - 5]}_{_digest(raw, 4)}"


def entity_name(key: str, schema: str, table: str, driver: str) -> str:
    """`<key>_<table>`, or `<key>_<schema>_<table>` outside the driver's default schema."""
    parts = [key]
    if schema != DEFAULT_SCHEMA.get(driver, schema):
        parts.append(sanitise(schema))
    parts.append(sanitise(table))
    return "_".join(parts)


def warehouse_of(name: str) -> str:
    """The key an entity belongs to. Unambiguous because a key contains no `_`; "" for a name
    with none, which no warehouse could have made."""
    key, sep, _ = name.partition("_")
    return key if sep else ""


def sql_alias_of(name: str, kind: str) -> str:
    """A fixed 10-character SQL alias for an entity, so every member's alias is
    `<10 chars>__<member>` whatever the entity name's length."""
    return f"{'v' if kind == 'view' else 'c'}_{_digest(name, 8)}"


def _snake_length(member: str) -> int:
    # Cube snake-cases a member name into its alias, so `orderTotal` costs one more character.
    return len(member) + sum(1 for index, ch in enumerate(member) if index and ch.isupper())


def alias_fits(alias_entity: str, member: str, driver: str = "") -> bool:
    """Whether Cube's alias for `member`, granularity suffix included, fits the database."""
    limit = ALIAS_LIMIT.get(driver, DEFAULT_ALIAS_LIMIT)
    return len(alias_entity) + 2 + _snake_length(member) + GRANULARITY <= limit


def member_name(column: str, driver: str = "") -> str:
    """The member a column becomes: the column itself when Cube accepts it and its alias fits,
    otherwise a sanitised, lowercased, truncated name with a hash. `sql:` keeps the column."""
    if IDENT.match(column) and alias_fits("c_00000000", column, driver):
        return column
    # Lowercased, which is what makes the truncated name fit: no camelCase expansion is left.
    return sanitise(column)


def quote(driver: str, ident: str) -> str:
    """An identifier as the database must see it: quoted, in the case introspection returned,
    so `Order Items`, `OrderTotal` and a column named `order` all reach the database intact."""
    mark = "`" if driver in BACKTICK_DRIVERS else '"'
    return f"{mark}{ident.replace(mark, mark * 2)}{mark}"


def path_of(kind: str, name: str) -> str:
    """Where an entity lives: one per file, in its warehouse's folder."""
    return f"{kind}s/{warehouse_of(name)}/{name}.yml"


def warehouses_in(paths: list[str]) -> set[str]:
    """The keys whose folders hold a file among `paths`."""
    return {
        parts[1]
        for parts in (path.split("/") for path in paths)
        if len(parts) == 3 and parts[0] in ("cubes", "views") and parts[2].endswith(".yml")
    }


def stray(paths: list[str], keys: set[str]) -> list[str]:
    """Model files outside every warehouse's folders: a flat file left from before warehouses,
    or one under a key no row names. Cube still compiles them, so they are worth deleting."""
    return sorted(
        path
        for path in paths
        if path.endswith(".yml")
        and not (
            len(parts := path.split("/")) == 3
            and parts[0] in ("cubes", "views")
            and parts[1] in keys
        )
    )
