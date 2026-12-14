from dataclasses import dataclass, field

import httpx
import yaml

from ...core.warehouses import Warehouse
from ..client import StoreError, open_store, throwaway
from ..schema import CubeQuery
from .warehouse import Column, ForeignKey, Schema, Table

BOOT_TIMEOUT_S = 90.0

# Under the store's proxy cap, so this side reports: at 180 it could never elapse and a slow
# warehouse arrived as a generic 502.
PROBE_QUERY_TIMEOUT_S = 110.0

# Cube's own ceiling. More constraints or statistics than this is reported as truncated rather
# than silently half-read.
ROW_LIMIT = 50_000
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")

COLUMN_COLUMNS = ("table_schema", "table_name", "column_name", "data_type")
KEY_COLUMNS = (
    "table_schema",
    "table_name",
    "constraint_type",
    "cols",
    "ref_schema",
    "ref_table",
    "ref_cols",
)
STAT_COLUMNS = ("table_schema", "table_name", "column_name", "distinct_value", "null_frac")


@dataclass(frozen=True)
class Dialect:
    # One row per constraint, and cardinality plus null rate per column without scanning tables.
    keys_sql: str
    stats_sql: str = ""


def _not_system(column: str) -> str:
    return f"{column} NOT IN ({', '.join(repr(name) for name in SYSTEM_SCHEMAS)})"


COLUMNS_SQL = f"""
  SELECT table_schema, table_name, column_name, data_type
  FROM information_schema.columns
  WHERE {_not_system("table_schema")}
"""
# Every driver rather than per dialect: `information_schema.columns` is ANSI, and
# `/playground/db-schema` is served only in dev mode.


POSTGRES = Dialect(
    keys_sql=f"""
      SELECT
        ns.nspname                                    AS table_schema,
        rel.relname                                   AS table_name,
        con.contype::text                             AS constraint_type,
        (SELECT string_agg(att.attname, ',' ORDER BY u.ord)
           FROM unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord)
           JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = u.attnum
        )                                             AS cols,
        COALESCE(fns.nspname, '')                     AS ref_schema,
        COALESCE(fref.relname, '')                    AS ref_table,
        COALESCE((SELECT string_agg(att.attname, ',' ORDER BY u.ord)
           FROM unnest(con.confkey) WITH ORDINALITY AS u(attnum, ord)
           JOIN pg_attribute att ON att.attrelid = con.confrelid AND att.attnum = u.attnum
        ), '')                                        AS ref_cols
      FROM pg_constraint con
      JOIN pg_class rel ON rel.oid = con.conrelid
      JOIN pg_namespace ns ON ns.oid = rel.relnamespace
      LEFT JOIN pg_class fref ON fref.oid = con.confrelid
      LEFT JOIN pg_namespace fns ON fns.oid = fref.relnamespace
      WHERE con.contype IN ('p', 'f') AND {_not_system("ns.nspname")}
    """,
    # pg_stats is the planner's own sample — no table scan. Rows are missing for
    # anything autovacuum has not analysed yet, so treat absence as "unknown".
    stats_sql=f"""
      SELECT schemaname AS table_schema,
             tablename  AS table_name,
             attname    AS column_name,
             n_distinct AS distinct_value,
             null_frac  AS null_frac
      FROM pg_stats
      WHERE {_not_system("schemaname")}
    """,
)

# A driver with no dialect still gets tables, columns and types from Cube, so its
# cubes are emitted without joins rather than not at all.
DIALECTS: dict[str, Dialect] = {"postgres": POSTGRES}


@dataclass
class Introspection:
    schemas: dict[str, Schema] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    # A catalog query hit Cube's row ceiling, so keys or statistics are incomplete.
    truncated: bool = False

    def summary(self) -> list[dict]:
        entries = [
            {
                "schema": name,
                "tables": len(schema.tables),
                "keyed": sum(1 for table in schema.tables if table.primary_key),
            }
            for name, schema in self.schemas.items()
        ]
        entries.sort(key=lambda entry: (-entry["tables"], entry["schema"]))
        return entries


async def introspect(warehouse: Warehouse, timeout: float = BOOT_TIMEOUT_S) -> Introspection:
    """Read one warehouse's tables, keys and statistics through Cube.

    On its own throwaway ref, `probe-<key>-<hex>`, holding the probe cubes and nothing else: the
    served model is neither read nor touched, and a served model that has stopped compiling
    cannot stop the database being read."""

    catalog = Introspection()

    # Probe cubes wrap a catalog SELECT each; their output columns become string dimensions
    # we can query back as rows.
    dialect = DIALECTS.get(warehouse.driver)
    probes: list[tuple[str, str, tuple[str, ...]]] = [
        ("probe_columns", COLUMNS_SQL, COLUMN_COLUMNS)
    ]
    if dialect:
        probes.append(("probe_keys", dialect.keys_sql, KEY_COLUMNS))
        if dialect.stats_sql:
            probes.append(("probe_stats", dialect.stats_sql, STAT_COLUMNS))
    else:
        catalog.notes.append(
            f"no constraint SQL for driver {warehouse.driver!r} — cubes will have no joins "
            "and no primary keys"
        )

    # Cube caches a result under its SQL, so a re-read sending the SQL of the read before it
    # gets that read's answer. A predicate naming this read makes every read new SQL; the
    # store's REST door refuses `renewQuery`.
    probe = throwaway("probe", warehouse.key)
    fresh = f"\n  AND '{probe}' <> ''"
    cubes = []
    for name, sql, columns in probes:
        body: dict = {
            "name": name,
            "sql": sql + fresh,
            # Which warehouse this probe reads: every other one is left alone.
            "data_source": warehouse.key,
            "measures": [{"name": "count", "type": "count"}],
        }
        if columns:
            body["dimensions"] = [{"name": name, "sql": name, "type": "string"} for name in columns]
        cubes.append(body)
    files = {f"cubes/{warehouse.key}/probe.yml": yaml.safe_dump({"cubes": cubes}, sort_keys=False)}

    rows: dict[str, list[dict]] = {}
    async with await open_store() as store:
        try:
            # One request makes the ref holding exactly the probe, so it never serves anything
            # else first.
            await store.put_model(probe, files, if_rev=0)
            cube = store.at(probe, timeout=PROBE_QUERY_TIMEOUT_S)
            try:
                await cube.wait_until_compiled(timeout=timeout)
            except StoreError as exc:
                raise RuntimeError(f"the probe model did not compile: {exc}") from None

            for name, _, columns in probes:
                if not columns:
                    continue
                query = CubeQuery.model_validate(
                    {
                        "dimensions": [f"{name}.{column}" for column in columns],
                        "limit": ROW_LIMIT,
                    }
                )
                try:
                    loaded = await cube.load(query)
                except StoreError as exc:
                    # Columns are the catalog itself and keys make joins legal, so losing
                    # either is fatal. Statistics only sharpen the model's judgment.
                    if name != "probe_stats":
                        raise RuntimeError(f"{name}: {str(exc)[:400]}") from None
                    catalog.notes.append(f"statistics unavailable: {str(exc)[:400]}")
                    continue
                rows[name] = [
                    {column: row.get(f"{name}.{column}") for column in columns}
                    for row in loaded.rows
                ]
                if len(rows[name]) >= ROW_LIMIT:
                    catalog.truncated = True
                    catalog.notes.append(
                        f"{name} returned Cube's maximum of {ROW_LIMIT} rows — some keys or "
                        "statistics are missing, so check the joins on a large schema"
                    )
        finally:
            # Leaving it would keep a ref nobody reads; the sweep catches one this misses.
            try:
                await store.delete_ref(probe)
            except StoreError:
                pass

    # Every probe dimension is declared as a string, so statistics arrive as strings: converted
    # once here, and anything unparsable left as None.
    statistics: dict[tuple[str, str, str], dict] = {}
    for row in rows.get("probe_stats", []):
        numbers = {}
        for key in ("distinct_value", "null_frac"):
            try:
                numbers[key] = float(row[key])
            except (KeyError, TypeError, ValueError):
                numbers[key] = None
        statistics[(row["table_schema"], row["table_name"], row["column_name"])] = numbers

    # One row per column, so the schema/table shape is rebuilt from them. The sorts are because
    # a picker whose table order moves between reads is worse than a merely alphabetical one.
    by_table: dict[tuple[str, str], list[dict]] = {}
    for row in rows.get("probe_columns", []):
        schema_name, table_name = row["table_schema"], row["table_name"]
        if schema_name in SYSTEM_SCHEMAS:
            continue
        by_table.setdefault((schema_name, table_name), []).append(row)

    for (schema_name, table_name), columns in sorted(by_table.items()):
        schema = catalog.schemas.setdefault(schema_name, Schema())
        table = Table(name=table_name, schema=schema_name)
        for raw_column in columns:
            stat = statistics.get((schema_name, table_name, raw_column["column_name"]), {})
            table.columns.append(
                Column(
                    name=raw_column["column_name"],
                    data_type=raw_column.get("data_type") or "",
                    distinct=stat.get("distinct_value"),
                    null_fraction=stat.get("null_frac"),
                )
            )
        schema.tables.append(table)

    for row in rows.get("probe_keys", []):
        schema = catalog.schemas.get(row["table_schema"])
        table = schema.table(row["table_name"]) if schema else None
        if table is None:
            continue
        key_columns = [name for name in (row.get("cols") or "").split(",") if name]
        if row["constraint_type"] == "p":
            table.primary_key = key_columns
        elif row["constraint_type"] == "f":
            # A cube references a joined cube by bare name, so a foreign key into another
            # schema is not expressible.
            if (row.get("ref_schema") or row["table_schema"]) != row["table_schema"]:
                continue
            table.foreign_keys.append(
                ForeignKey(
                    columns=key_columns,
                    ref_table=row["ref_table"],
                    ref_columns=[name for name in (row.get("ref_cols") or "").split(",") if name],
                )
            )

    return catalog


async def reach(warehouse: Warehouse, timeout: float = BOOT_TIMEOUT_S) -> str:
    """Whether the running Cube can query this warehouse: "" when it can, otherwise why not.

    One cube selecting a constant, with `data_source: <key>`, on its own `check-<key>-<hex>`
    ref, which is deleted afterwards. It answers only about the connection, so it works the same
    before anything is modelled and after; a key the running deployment does not declare yet
    comes back as that (`StoreError.explain`), which is what a pending Apply looks like."""
    name = f"{warehouse.key}_reach"
    files = {
        f"cubes/{warehouse.key}/{name}.yml": yaml.safe_dump(
            {
                "cubes": [
                    {
                        "name": name,
                        "sql": "SELECT 1 AS one",
                        "data_source": warehouse.key,
                        "measures": [{"name": "count", "type": "count"}],
                    }
                ]
            },
            sort_keys=False,
        )
    }
    checked = throwaway("check", warehouse.key)
    async with await open_store() as store:
        try:
            await store.put_model(checked, files, if_rev=0)
            cube = store.at(checked, timeout=PROBE_QUERY_TIMEOUT_S)
            await cube.wait_until_compiled(timeout=timeout)
            await cube.load(CubeQuery.model_validate({"measures": [f"{name}.count"]}))
            return ""
        except (StoreError, httpx.RequestError) as exc:
            return str(exc) or type(exc).__name__
        finally:
            try:
                await store.delete_ref(checked)
            except StoreError:
                pass
