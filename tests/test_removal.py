"""Removing a warehouse: the plan a person confirms, and the job that takes it off every ref.

A fake store holds two refs, each with two warehouses, so what must go and what must stay are
both visible. Cube is the fake's: it compiles unless `refuse` is set.
"""

import pytest

from praxis.api.onboarding import removal
from praxis.core import boards, db, warehouses
from praxis.core import deployment as connection
from praxis.core.warehouses import Warehouse
from praxis.modelstore.catalog import Catalog
from praxis.modelstore.editing import drafts
from praxis.modelstore.modelgen.steps import StepFailed

RETAIL = {
    "cubes/retail/retail_sales.yml": "cubes:\n- name: retail_sales\n",
    "views/retail/retail_v.yml": "views:\n- name: retail_v\n",
}
CRM = {"cubes/crm/crm_people.yml": "cubes:\n- name: crm_people\n"}


def serving(files: dict[str, str]) -> Catalog:
    """Cube's answer for a ref: `<entity>.count` for every entity a file names."""
    names = [path.rsplit("/", 1)[1].removesuffix(".yml") for path in files]
    return Catalog.from_meta(
        {
            "cubes": [
                {"name": n, "type": "cube", "measures": [{"name": f"{n}.count", "type": "count"}]}
                for n in names
            ]
        }
    )


@pytest.fixture
async def store(monkeypatch, model_store, opening):
    await db.create_tables()
    await connection.ensure()
    for key in ("retail", "crm"):
        await warehouses.add(Warehouse(key=key, driver="postgres"))
    held = model_store(
        main={**RETAIL, **CRM},
        sales={**RETAIL},
        **{"check-retail-0a1b2c3d": dict(RETAIL)},
    )
    held.served = serving
    monkeypatch.setattr(removal, "open_store", opening(held))
    return held


async def tile_on(query: dict) -> str:
    board = await boards.create("Sales")
    return (await boards.add_tile(board.id, "A tile", query, {"type": "table"})).id


async def confirmed_and_run(key: str) -> dict:
    planned = await removal.plan(key)
    await warehouses.begin_removal(key, [t["id"] for t in planned.tiles], planned.refs)
    return await removal.remove(key, lambda *_: None)


async def test_the_plan_lists_every_ref_tile_and_draft_and_changes_its_id(store):
    tile = await tile_on({"measures": ["retail_sales.count"]})
    await tile_on({"measures": ["crm_people.count"]})
    drafts.sync("sales", dict(RETAIL), 1)
    drafts.save("sales", "views/retail/retail_v.yml", "views: []\n")

    planned = await removal.plan("retail")

    assert planned.refs == ["main", "sales"], "throwaways are not shown"
    assert planned.emptied == ["sales"]
    assert [t["id"] for t in planned.tiles] == [tile]
    assert planned.tiles[0]["already_broken"] is False
    assert planned.drafts == ["sales"]
    first = planned.removal_id
    await tile_on({"dimensions": ["retail_sales.region"]})
    assert (await removal.plan("retail")).removal_id != first


async def test_removal_takes_the_folders_off_every_ref_and_nothing_else(store):
    tile = await tile_on({"measures": ["retail_sales.count"]})
    kept = await tile_on({"measures": ["crm_people.count"]})

    summary = await confirmed_and_run("retail")

    assert summary["refs"] == ["main", "sales"]
    assert store.refs["main"] == CRM
    assert store.refs["sales"] == {}, "a ref left empty is kept, empty"
    assert "check-retail-0a1b2c3d" not in store.refs, "a throwaway holding it is deleted"
    assert await boards.tile(tile) is not None
    assert [t.id for b in await boards.list_dashboards() for t in await boards.tiles(b.id)] == [
        kept
    ]
    assert await warehouses.get("retail") is None
    assert (await connection.state())["pending_apply"]["retail"] == {"removed": True}


async def test_a_draft_loses_the_folders_and_keeps_its_other_edits(store):
    drafts.sync("main", {**RETAIL, **CRM}, 1)
    drafts.save("main", "views/crm/crm_mine.yml", "views: []\n")
    await confirmed_and_run("retail")
    assert drafts.files("main") == {**CRM, "views/crm/crm_mine.yml": "views: []\n"}
    assert drafts.origin_at("main").rev == 2, "it was current, so it follows the save"


async def test_a_ref_already_failing_to_compile_is_saved_without_the_check(store):
    store.refuse = "some other cube is broken"
    await confirmed_and_run("retail")
    assert store.refs["main"] == CRM


async def test_a_save_that_fails_everywhere_removes_nothing(store, monkeypatch):
    async def refused(*_args, **_kwargs):
        from praxis.modelstore.editing.refs import Landed

        return Landed(False, "changed", "someone saved it")

    monkeypatch.setattr(removal.refs, "deploy", refused)
    with pytest.raises(StepFailed, match="nothing was removed"):
        await confirmed_and_run("retail")
    found = await warehouses.get("retail")
    assert found is not None and not found.removing and "removal" not in found.state


async def test_a_tile_nobody_confirmed_stops_it_after_the_refs(store):
    await warehouses.begin_removal("retail", [], ["main", "sales"])
    late = await tile_on({"measures": ["retail_sales.count"]})
    with pytest.raises(StepFailed, match="nobody confirmed"):
        await removal.remove("retail", lambda *_: None)
    assert await boards.tile(late) is not None
    assert (await warehouses.get("retail")).removing, "retry finishes it"


def test_a_tiles_members_are_found_by_name_wherever_they_sit():
    query = {
        "measures": ["retail_sales.count"],
        "timeDimensions": [{"dimension": "retail_sales.day", "granularity": "day"}],
        "filters": [{"or": [{"member": "crm_people.region", "operator": "set"}]}],
    }
    assert removal.names_key(query, "retail") == ["retail_sales.count", "retail_sales.day"]
    assert removal.names_key(query, "crm") == ["crm_people.region"]
