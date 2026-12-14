import asyncio
import json
import os
from dataclasses import MISSING, fields

import pytest

from praxis.core import db, warehouses
from praxis.core import deployment as _deployment
from praxis.core.config import settings
from praxis.core.warehouses import Warehouse
from praxis.modelstore.modelgen.decide import (
    CubeDecision,
    Enrichment,
    MeasureDecision,
    MemberDescription,
    ViewCube,
    ViewDecision,
)
from praxis.modelstore.modelgen.warehouse import (
    Column,
    ForeignKey,
    Schema,
    Table,
    dump_schema,
    load_schema,
)


@pytest.fixture
async def store():
    await db.create_tables()
    return _deployment


async def test_the_first_ensure_mints_secrets_and_later_ones_keep_them(store):
    """Re-minting would orphan a deployment already running from the old hand-over."""
    first = await store.ensure()
    assert first.api_secret and first.store_token and first.sandbox_token
    assert not first.deployed
    again = await store.ensure()
    assert again == first


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX file modes")
async def test_the_database_is_owner_only(store):
    """It holds database passwords in plaintext, so the file mode is the only thing guarding
    them."""
    assert settings.db_path.stat().st_mode & 0o777 == 0o600


async def test_patch_moves_only_the_addresses_it_is_given(store):
    minted = await store.ensure()
    await store.patch(store_url="http://store")
    await store.patch(sandbox_url="http://box")
    loaded = await store.current()
    assert (loaded.store_url, loaded.sandbox_url) == ("http://store", "http://box")
    assert loaded.api_secret == minted.api_secret


async def test_state_merges_at_the_top_level(store):
    await store.ensure()
    await store.save_state({"default_ref": "sales"})
    await store.save_state({"other": {"a": 1}})
    assert await store.state() == {"default_ref": "sales", "other": {"a": 1}}


async def test_marking_two_keys_pending_keeps_both(store):
    """One `json_set` per key: a read-then-write would let one mark overwrite the other."""
    await store.ensure()
    await asyncio.gather(store.mark_pending("shop"), store.mark_pending("crm"))
    pending = (await store.state())["pending_apply"]
    assert set(pending) == {"shop", "crm"}
    await store.mark_pending("crm", removed=True)
    await store.forget_pending(["shop"])
    assert (await store.state())["pending_apply"] == {"crm": {"removed": True}}


def test_a_pending_key_is_settled_only_by_a_passing_check_that_started_after_it():
    state = {"pending_apply": {"shop": {"since": 10.0}, "crm": {"removed": True}}}
    assert set(_deployment.pending(state, {})) == {"shop", "crm"}
    before = {"shop": {"status": "ok", "started_at": 9.0}}
    assert "shop" in _deployment.pending(state, before)
    failed = {"shop": {"status": "failed", "started_at": 11.0}}
    assert "shop" in _deployment.pending(state, failed)
    after = {"shop": {"status": "ok", "started_at": 11.0}}
    assert set(_deployment.pending(state, after)) == {"crm"}, "a removal waits for /applied"


# --- what leaves the process -------------------------------------------------


def test_schema_survives_the_round_trip():
    """A lost field here means a re-run silently builds a different model."""
    back = load_schema(json.loads(json.dumps(dump_schema(SCHEMA))))
    assert back == SCHEMA


def test_schema_round_trip_keeps_the_derived_types():
    back = load_schema(dump_schema(SCHEMA))
    line = back.table("invoice_line")
    assert line.column("unit_price").type == "number"
    assert line.key_columns == {"invoice_line_id", "invoice_id"}
    assert back.table("invoice").primary_key == ["invoice_id"]


def test_the_fixture_sets_every_warehouse_field():
    """What makes the round trip above mean anything. A field the fixture never sets is equal on
    both sides whatever the loader does with it, so an enumerating loader could drop a new field
    with every test still passing. No pydantic model needs this: `model_dump` walks
    `model_fields`, so its symmetry does not depend on a fixture."""
    instances = {Schema: [SCHEMA], Table: SCHEMA.tables, Column: [], ForeignKey: []}
    for table in SCHEMA.tables:
        instances[Column] += table.columns
        instances[ForeignKey] += table.foreign_keys

    for cls, seen in instances.items():
        for f in fields(cls):
            default = f.default_factory() if f.default_factory is not MISSING else f.default
            assert any(getattr(i, f.name) != default for i in seen), (
                f"{cls.__name__}.{f.name} is left at its default everywhere in SCHEMA, so no "
                "round-trip assertion can see it disappear"
            )


def test_a_key_the_dataclass_does_not_have_is_refused_rather_than_dropped():
    """`load_schema` builds with `**raw` instead of picking fields, which is what makes a newly
    added field survive without anyone editing the loader. The cost is the right one: a key that
    is not a field fails here rather than vanishing days later during `views`."""
    raw = dump_schema(SCHEMA)
    raw["tables"][0]["columns"][0]["comment"] = "not a field"
    with pytest.raises(TypeError, match="comment"):
        load_schema(raw)


def test_enrichment_survives_the_round_trip():
    back = Enrichment.model_validate(json.loads(json.dumps(ENRICHMENT.model_dump())))
    assert back == ENRICHMENT
    assert back.counts == ENRICHMENT.counts


# --- the state a step leaves behind ------------------------------------------

SCHEMA = Schema(
    tables=[
        Table(
            name="invoice_line",
            # Not "public": a field left at its default is invisible to a round-trip test,
            # which `test_the_fixture_sets_every_warehouse_field` below is what enforces.
            schema="sales",
            columns=[
                Column(name="invoice_line_id", data_type="integer", distinct=-1.0),
                Column(name="invoice_id", data_type="integer"),
                Column(name="unit_price", data_type="numeric", null_fraction=0.0),
            ],
            primary_key=["invoice_line_id"],
            foreign_keys=[
                ForeignKey(columns=["invoice_id"], ref_table="invoice", ref_columns=["invoice_id"])
            ],
        ),
        Table(name="invoice", primary_key=["invoice_id"]),
    ]
)

ENRICHMENT = Enrichment(
    cubes={
        "invoice_line": CubeDecision(
            description="One line of an invoice.",
            members=[MemberDescription(name="unit_price", description="Price per unit.")],
            measures=[
                MeasureDecision(
                    column="unit_price",
                    name="revenue",
                    aggregation="sum",
                    expression="{CUBE}.unit_price * {CUBE}.quantity",
                    description="Line revenue.",
                    ai_context="Prefer this over unit_price.",
                )
            ],
        )
    },
    views=[
        ViewDecision(
            name="sales",
            description="Line-level sales.",
            ai_context="Use for revenue questions.",
            cubes=[ViewCube(join_path="invoice_line", includes=["unit_price"])],
        )
    ],
    rejected=["invoice_line.bad_measure: not additive"],
    repaired=["invoice_line.revenue"],
    dropped=["invoice.total"],
)


async def test_state_survives_sqlite(store):
    """The whole point: views can read what cubes decided, days later."""
    await warehouses.add(Warehouse(key="shop", driver="postgres"))
    await warehouses.save_state(
        "shop", {"schema": dump_schema(SCHEMA), "enrichment": ENRICHMENT.model_dump()}
    )
    state = (await warehouses.get("shop")).state
    assert load_schema(state["schema"]) == SCHEMA
    assert Enrichment.model_validate(state["enrichment"]) == ENRICHMENT
