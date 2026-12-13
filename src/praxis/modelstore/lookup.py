"""One result's values as the next query's filter: how a chat answers across two warehouses.

Cube cannot join two data sources, and the gate refuses a query naming members of both. What a
chat can do instead is ask one warehouse, then ask the other *for the keys the first returned*:
`a_accounts.account_id` from the first result becomes an `equals` filter on
`b_tickets.account_ref` in the second. The values never pass through the model — a model
re-typing three thousand ids drops some — so the server reads them off the stored result.

Every refusal here is a way the second answer would be wrong while looking right:

- **A cut-off first result.** It holds at most `max_rows` rows, and one that reached the cap may
  have more. Filtering by it would silently answer for part of the keys.
- **Too many values.** An `IN` list past `max_values` is slow everywhere and refused by some
  warehouses; narrowing the first query is the answer.
- **A time, a measure or two types.** A measure is a total, never a key. A time matches by range,
  not by value. A number matched against a string matches nothing, or the wrong thing.

Whether the two columns *mean* the same thing is not decided here. Across two warehouses nothing
says `account_id` and `account_ref` number the same accounts, so the chat asks the user (`across`).
"""

from dataclasses import dataclass

from .catalog import Catalog
from .definitions import warehouse_of


@dataclass
class Lookup:
    member: str
    column: str
    # Distinct values carried over.
    values: int = 0
    # The filter to add to the second query; None when refused.
    filter: dict | None = None
    # The two columns are in different warehouses, so whether they match is the user's call.
    across: bool = False
    refusal: str = ""


def _entity(member_id: str) -> str:
    return member_id.split(".", 1)[0]


def plan(
    rows: list[dict],
    columns: list[dict],
    row_count: int,
    *,
    column: str,
    member: str,
    catalog: Catalog,
    max_rows: int,
    max_values: int,
) -> Lookup:
    """The filter that carries `column`'s values from a stored result onto `member`, or the
    reason it would give a wrong answer. `columns` is the result's header, as stored with it."""
    found = Lookup(member=member, column=column)
    source = next((c for c in columns if c.get("id") == column), None)
    if source is None:
        listed = ", ".join(c.get("id", "?") for c in columns)
        found.refusal = f"The earlier result has no column {column!r}. Its columns: {listed}."
        return found
    target = catalog.get(member)
    if target is None:
        near = ", ".join(catalog.nearest(member)) or "none"
        found.refusal = f"{member!r} is not in the model. Nearest: {near}."
        return found
    if source.get("kind") != "dimension" or target.kind != "dimension":
        found.refusal = (
            "Both sides of a lookup are dimensions: a measure is a total, never a key. "
            f"{column} is a {source.get('kind')} and {member} a {target.kind}."
        )
        return found
    if "time" in (source.get("type"), target.type):
        found.refusal = (
            "A time is matched by range, not by value. Filter the second query with a "
            "dateRange covering the first result's dates instead."
        )
        return found
    if source.get("type") != target.type:
        found.refusal = (
            f"{column} is a {source.get('type')} and {member} a {target.type}, so their values "
            "would not match. Look up a column of the same type."
        )
        return found
    if row_count >= max_rows:
        found.refusal = (
            f"The earlier result reached the {max_rows:,}-row limit, so it may be missing keys, "
            "and filtering by it would answer for only some of them. Narrow that query (fewer "
            "dimensions, a filter, a shorter range) and run it again."
        )
        return found

    values = sorted({str(row[column]) for row in rows if row.get(column) not in (None, "")})
    found.values = len(values)
    if not values:
        found.refusal = (
            f"The earlier result has no values in {column}, so there is nothing to look up."
        )
        return found
    if len(values) > max_values:
        found.refusal = (
            f"{column} has {len(values):,} distinct values in the earlier result, past the "
            f"{max_values:,} a lookup carries. Narrow that query so it returns fewer keys."
        )
        return found

    found.across = warehouse_of(_entity(column)) != warehouse_of(_entity(member))
    found.filter = {"member": member, "operator": "equals", "values": values}
    return found
