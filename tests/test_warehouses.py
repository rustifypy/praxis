"""The warehouse rows: the key rule, which keys count, and writes that never overwrite each
other — a check and a rebuild of one warehouse run at once, and the slower check must lose."""

import asyncio

import pytest

from praxis.core import db, warehouses
from praxis.core import deployment as _deployment
from praxis.core.warehouses import Warehouse


@pytest.fixture
async def shop():
    await db.create_tables()
    await _deployment.ensure()
    await warehouses.add(
        Warehouse(key="shop", driver="postgres", label="Shop", credentials={"CUBEJS_DB_NAME": "s"})
    )
    return "shop"


@pytest.mark.parametrize(
    "key, ok",
    [
        ("retail", True),
        ("db1", True),
        ("abcdefghij", True),
        ("abcdefghijk", False),  # eleven
        ("sales_eu", False),  # `_` is the separator in every name
        ("Retail", False),
        ("1db", False),
        ("default", False),  # Cube's own data source
        ("", False),
    ],
)
def test_the_key_rule(key, ok):
    assert (warehouses.valid_key(key) == "") is ok


def test_variables_cube_reads_only_for_every_warehouse_are_refused_on_one():
    assert warehouses.refused_variables({"CUBEJS_DB_HOST": "h", "CUBEJS_DB_QUERY_LIMIT": "5"}) == [
        "CUBEJS_DB_QUERY_LIMIT"
    ]


async def test_a_row_round_trips_whatever_variables_were_typed(shop):
    found = await warehouses.get(shop)
    assert found is not None
    assert found.credentials == {"CUBEJS_DB_NAME": "s"}
    assert (found.name, found.driver, found.modelled) == ("Shop", "postgres", False)


async def test_a_warehouse_being_removed_is_not_a_known_key_and_is_removed(shop):
    assert await warehouses.known_keys() == {shop}
    async with db.connect() as conn:
        await conn.execute(db.warehouses.update().values(removing=1))
    assert await warehouses.known_keys() == set()
    assert await warehouses.removed_keys() == {shop}


async def test_a_removed_key_awaiting_apply_is_removed(shop):
    await _deployment.mark_pending("gone", removed=True)
    assert await warehouses.removed_keys() == {"gone"}


async def test_a_check_and_a_rebuild_of_one_warehouse_both_keep_their_writes(shop):
    check_id = await warehouses.start_check(shop)
    await asyncio.gather(
        warehouses.save_state(shop, {"bodies": {"a": {}}, "ref": "main"}),
        warehouses.save_step(shop, "cubes", {"status": "done"}),
        warehouses.finish_check(shop, check_id, "ok", ""),
    )
    found = await warehouses.get(shop)
    assert found.state == {"bodies": {"a": {}}, "ref": "main"}
    assert found.modelled
    assert found.steps == {"cubes": {"status": "done"}}
    assert found.last_check["status"] == "ok"


async def test_an_older_check_finishing_after_a_newer_one_does_not_overwrite_it(shop):
    older = await warehouses.start_check(shop)
    newer = await warehouses.start_check(shop)
    assert await warehouses.finish_check(shop, newer, "ok", "")
    assert not await warehouses.finish_check(shop, older, "failed", "old password")
    found = await warehouses.get(shop)
    assert found.last_check["check_id"] == newer
    assert found.last_check["status"] == "ok"


async def test_reset_forgets_what_the_previous_database_told_us(shop):
    await warehouses.save_state(shop, {"introspection": {"public": {}}})
    await warehouses.save_step(shop, "cubes", {"status": "done"})
    await warehouses.start_check(shop)
    await warehouses.reset(shop)
    found = await warehouses.get(shop)
    assert (found.state, found.steps, found.last_check) == ({}, {}, {})
