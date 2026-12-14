"""A chat answering across two warehouses: one result's values as the next query's filter.

The refusals are `lookup.plan`, pure. Asking the user and remembering the answer are
`run_query`, driven for real with `emit` left alone, so the payloads are what reaches a browser.
"""

import asyncio
import json

import pytest

from praxis.core import db, transcript
from praxis.llm_turn.session import QueryRecord, Session, matched_pairs
from praxis.llm_turn.tools import trace
from praxis.llm_turn.tools.query import EVENT_KEYS, build_query_tools
from praxis.modelstore import lookup
from praxis.modelstore.catalog import Catalog

META = {
    "cubes": [
        {
            "name": "retail_stores",
            "type": "cube",
            "measures": [{"name": "retail_stores.units", "type": "sum"}],
            "dimensions": [
                {"name": "retail_stores.store_id", "type": "string"},
                {"name": "retail_stores.opened_at", "type": "time"},
                {"name": "retail_stores.size", "type": "number"},
            ],
        },
        {
            "name": "retail_sales",
            "type": "cube",
            "measures": [{"name": "retail_sales.units", "type": "sum"}],
            "dimensions": [{"name": "retail_sales.store_id", "type": "string"}],
        },
        {
            "name": "finance_invoices",
            "type": "cube",
            "measures": [{"name": "finance_invoices.amount", "type": "sum"}],
            "dimensions": [
                {"name": "finance_invoices.store_ref", "type": "string"},
                {"name": "finance_invoices.issued_at", "type": "time"},
            ],
        },
    ]
}
COLUMNS = [
    {"id": "retail_stores.store_id", "kind": "dimension", "type": "string"},
    {"id": "retail_stores.units", "kind": "measure", "type": "number"},
]
ROWS = [
    {"retail_stores.store_id": "S2", "retail_stores.units": 9},
    {"retail_stores.store_id": "S1", "retail_stores.units": 4},
    {"retail_stores.store_id": "S1", "retail_stores.units": 1},
    {"retail_stores.store_id": None, "retail_stores.units": 3},
]
SECOND = {"measures": ["finance_invoices.amount"], "dimensions": ["finance_invoices.store_ref"]}


@pytest.fixture
def two() -> Catalog:
    return Catalog.from_meta(META)


def planned(two, *, column="retail_stores.store_id", member="finance_invoices.store_ref", **kw):
    args = {"rows": ROWS, "columns": COLUMNS, "row_count": len(ROWS)} | kw
    return lookup.plan(
        args["rows"],
        args["columns"],
        args["row_count"],
        column=column,
        member=member,
        catalog=two,
        max_rows=args.get("max_rows", 5000),
        max_values=args.get("max_values", 5000),
    )


def test_distinct_values_become_one_equals_filter_and_blanks_are_dropped(two):
    found = planned(two)
    assert not found.refusal and found.across
    assert found.filter == {
        "member": "finance_invoices.store_ref",
        "operator": "equals",
        "values": ["S1", "S2"],
    }


def test_within_one_warehouse_is_a_lookup_nobody_is_asked_about(two):
    assert not planned(two, member="retail_sales.store_id").across


def test_a_result_that_reached_the_row_limit_is_refused(two):
    found = planned(two, row_count=5000)
    assert found.filter is None and "5,000-row limit" in found.refusal


def test_more_distinct_values_than_the_cap_is_refused(two):
    found = planned(two, max_values=1)
    assert found.filter is None and "2 distinct values" in found.refusal


@pytest.mark.parametrize(
    ("column", "member", "says"),
    [
        ("retail_stores.units", "finance_invoices.store_ref", "measure is a total"),
        ("retail_stores.store_id", "finance_invoices.amount", "measure is a total"),
        ("retail_stores.store_id", "finance_invoices.issued_at", "matched by range"),
        ("retail_stores.store_id", "retail_stores.size", "would not match"),
        ("retail_stores.nope", "finance_invoices.store_ref", "no column"),
        ("retail_stores.store_id", "finance_invoices.nope", "not in the model"),
    ],
)
def test_a_pair_that_cannot_be_one_key_is_refused_by_name(two, column, member, says):
    columns = [*COLUMNS, {"id": "retail_stores.size", "kind": "dimension", "type": "number"}]
    found = planned(two, column=column, member=member, columns=columns)
    assert found.filter is None and says in found.refusal


def test_a_column_with_no_values_is_refused(two):
    found = planned(two, rows=[{"retail_stores.store_id": None}])
    assert found.filter is None and "no values" in found.refusal


# --- through run_query ---------------------------------------------------------------------


@pytest.fixture
def cube2(cube, two):
    cube.served = two
    return cube


@pytest.fixture
async def chat(two, cube2):
    """A chat with one stored result from the retail warehouse, and the events its tools emit."""
    await db.create_tables()
    made = await transcript.create("lookup")
    result_id = await transcript.save_result(made.id, "t1", COLUMNS, ROWS)
    session = Session(
        catalog=two,
        client=cube2,
        chat_id=made.id,
        turn_id="t2",
        approvals=asyncio.Queue(),
    )
    session.executed.append(
        QueryRecord(
            query={},
            sql="",
            row_count=len(ROWS),
            duration_ms=1,
            warnings=[],
            columns=COLUMNS,
            result_id=result_id,
        )
    )
    return session, result_id


@pytest.fixture
def emitted(monkeypatch):
    events = []
    monkeypatch.setattr(trace, "emit", lambda event: events.append(event))
    return events


def asking(result_id: str) -> dict:
    return {
        "query": SECOND,
        "filter_from": {
            "result_id": result_id,
            "column": "retail_stores.store_id",
            "member": "finance_invoices.store_ref",
        },
    }


async def test_across_warehouses_the_user_is_asked_and_the_values_reach_cube(chat, emitted):
    session, result_id = chat
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")
    session.approvals.put_nowait("yes")

    answer = await run_query.ainvoke(asking(result_id))

    assert "Filtered by 2 values" in answer
    loaded = session.client.loaded[-1]
    assert {"member": "finance_invoices.store_ref", "operator": "equals",
            "values": ["S1", "S2"]} in loaded["filters"]  # fmt: skip
    approval = next(e for e in emitted if e.type == "approval")
    assert "retail_stores.store_id (retail)" in approval.data["question"]
    ended = next(e for e in emitted if e.type == "tool_end")
    assert set(ended.data) <= EVENT_KEYS
    # The query as written, with the lookup beside it: no values in the log.
    assert "filters" not in ended.data["query"]
    assert ended.data["lookup"]["confirmed"] is True
    assert json.loads(json.dumps(ended.data))["lookup"]["across"] == ["retail", "finance"]
    assert matched_pairs([{"type": "tool_end", "data": ended.data}]) == {
        ("retail_stores.store_id", "finance_invoices.store_ref")
    }


async def test_a_confirmed_pair_is_not_asked_again(chat, emitted):
    session, result_id = chat
    session.matched.add(("retail_stores.store_id", "finance_invoices.store_ref"))
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")

    answer = await run_query.ainvoke(asking(result_id))

    assert "Filtered by 2 values" in answer
    assert not [e for e in emitted if e.type == "approval"]


async def test_no_from_the_user_runs_nothing_and_says_what_to_ask(chat, emitted):
    session, result_id = chat
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")
    session.approvals.put_nowait("no")

    answer = await run_query.ainvoke(asking(result_id))

    assert "not the same key" in answer and not session.client.loaded
    ended = next(e for e in emitted if e.type == "tool_end")
    assert ended.data["ok"] is False and "confirmed" not in ended.data["lookup"]


async def test_a_result_of_another_chat_is_not_there(chat, emitted):
    session, _ = chat
    other = await transcript.create("other")
    foreign = await transcript.save_result(other.id, "t1", COLUMNS, ROWS)
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")

    answer = await run_query.ainvoke(asking(foreign))

    assert "No result" in answer and not session.client.loaded


async def test_outside_a_chat_nothing_can_be_asked_so_filter_from_is_refused(two, cube2, emitted):
    session = Session(catalog=two, client=cube2)
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")

    answer = await run_query.ainvoke(asking("abc"))

    assert "only in a chat" in answer and not session.client.loaded


async def test_a_looked_up_query_cannot_become_a_tile(chat, emitted, two):
    """The stored query leaves the carried values out: as a tile it would answer for all keys."""
    from praxis.core import boards
    from praxis.llm_turn.tools.dashboards import DashboardContext, build_dashboard_tools

    session, result_id = chat
    session.matched.add(("retail_stores.store_id", "finance_invoices.store_ref"))
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")
    await run_query.ainvoke(asking(result_id))
    board = await boards.create("Stores")
    tools = build_dashboard_tools(DashboardContext(catalog=two, executed=session.executed))
    add_tile = next(t for t in tools if t.name == "add_tile")
    chart = {"type": "bar", "x": "finance_invoices.store_ref", "y": ["finance_invoices.amount"]}

    refused = await add_tile.ainvoke(
        {"dashboard_id": board.id, "title": "x", "query": SECOND, "chart": chart}
    )
    assert "filter_from" in refused and not await boards.tiles(board.id)


async def test_a_lookup_that_matches_nothing_asks_for_a_check_before_zero(chat, emitted):
    """Same type, different form ("S001" against "s001") passes every check and finds nothing."""
    session, result_id = chat
    session.matched.add(("retail_stores.store_id", "finance_invoices.store_ref"))
    session.client.rows = []
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")

    answer = await run_query.ainvoke(asking(result_id))

    assert "None of the 2 looked-up values matched" in answer and "same form" in answer


def test_filter_from_names_its_three_fields_to_the_model(chat):
    session, _ = chat
    run_query = next(t for t in build_query_tools(session) if t.name == "run_query")
    schema = json.dumps(run_query.tool_call_schema.model_json_schema())
    assert all(name in schema for name in ("result_id", "column", "member"))


async def test_export_result_refuses_an_id_this_chat_has_not_reported(chat, emitted):
    from praxis.llm_turn.tools.code import build_code_tools

    session, _ = chat
    export = next(t for t in build_code_tools(session) if t.name == "export_result")
    answer = await export.ainvoke({"filename": "a.csv", "result_id": "nope"})
    assert "No result 'nope'" in answer
