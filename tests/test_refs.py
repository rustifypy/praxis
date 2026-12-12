"""The one save (`editing.refs`), the per-ref lock, and the rows and pointer (`core.refs`).

On the fake store: what is asserted is the order of the five steps, which ref each request names,
and what is left behind. Cube's verdict is `FakeStore.refuse`.
"""

import asyncio

import pytest

from praxis.core import db
from praxis.core import deployment as connection
from praxis.core import refs as ref_rows
from praxis.core.deployment import MAIN
from praxis.modelstore import definitions
from praxis.modelstore.client import RefBusy, StoreError, hidden
from praxis.modelstore.editing import refs

MODEL = {"cubes/album.yml": "cubes:\n  - name: album\n    sql_table: public.album\n"}
OTHER = {"cubes/album.yml": "cubes:\n  - name: album\n    sql_table: public.album_v2\n"}


@pytest.fixture
def store(model_store):
    return model_store(main=dict(MODEL), sales=dict(MODEL))


def checks(store) -> list[str]:
    return [name for name in store.made if hidden(name)]


# --- save -----------------------------------------------------------------------


async def test_one_save_is_a_check_ref_then_one_request_then_the_check_ref_goes(store):
    landed = await refs.save(store, "sales", OTHER, if_rev=1)
    assert landed.ok and landed.changed and landed.rev == 2
    [check] = checks(store)
    assert store.puts == [(check, 0), ("sales", 1)]
    assert store.dropped == [check]


async def test_a_rejected_model_never_reaches_the_ref(store):
    store.refuse = "Compile errors: bad"
    landed = await refs.save(store, "sales", OTHER, if_rev=1)
    assert (landed.ok, landed.kind) == (False, "rejected")
    assert "bad" in landed.validation.compile_error
    assert store.refs["sales"] == MODEL and store.revs["sales"] == 1
    assert store.dropped == checks(store)


async def test_a_build_keeps_its_rejected_check_ref_for_reading(store):
    store.refuse = "Compile errors: bad"
    landed = await refs.save(store, "sales", OTHER, if_rev=None, keep_rejected=True)
    [check] = checks(store)
    assert landed.validation.rejected_at == check
    assert check in store.refs and store.dropped == []


async def test_a_moved_ref_is_changed_since_you_opened_it(store):
    await store.put_model("sales", OTHER, if_rev=1)
    landed = await refs.save(store, "sales", MODEL, if_rev=1)
    assert (landed.ok, landed.kind) == (False, "changed")
    assert "changed since you opened it" in landed.reason
    assert store.refs["sales"] == OTHER


async def test_a_taken_name_is_a_conflict_that_deletes_nothing(store):
    landed = await refs.save(store, "sales", OTHER, if_rev=0)
    assert (landed.ok, landed.kind) == (False, "changed")
    assert "already exists" in landed.reason
    assert "sales" in store.refs and store.dropped == checks(store)


async def test_an_unchanged_model_makes_no_new_rev(store):
    landed = await refs.save(store, "sales", MODEL, if_rev=1)
    assert landed.ok and not landed.changed and landed.rev == 1


async def test_after_runs_under_the_lock_with_the_new_rev(store):
    seen = []

    def after(rev):
        seen.append((rev, refs.busy("sales")))

    await refs.save(store, "sales", OTHER, if_rev=1, after=after)
    assert seen == [(2, True)]


async def test_validate_saves_nothing_and_leaves_no_check_ref(store):
    trial = await refs.validate(store, "sales", OTHER)
    assert trial.ok
    assert store.refs["sales"] == MODEL
    assert [ref for ref, _ in store.puts] == checks(store) == store.dropped


async def test_an_unreachable_store_raises_and_leaves_the_ref(store):
    store.fail = "connection refused"
    with pytest.raises(StoreError):
        await refs.save(store, "sales", OTHER, if_rev=1)
    assert store.refs["sales"] == MODEL


# --- the lock ---------------------------------------------------------------------


async def test_a_second_save_during_the_write_is_busy_not_a_failure(store):
    inside, release = asyncio.Event(), asyncio.Event()

    async def after(_rev):
        inside.set()
        await release.wait()

    first = asyncio.create_task(refs.save(store, "sales", OTHER, if_rev=1, after=after))
    await inside.wait()
    with pytest.raises(RefBusy) as busy:
        await refs.save(store, "sales", MODEL, if_rev=2)
    assert busy.value.status == 409
    release.set()
    assert (await first).ok


async def test_a_job_waits_for_the_lock_instead(store):
    order = []

    async def holder():
        async with refs.held("sales"):
            order.append("held")
            await asyncio.sleep(0.01)
            order.append("released")

    task = asyncio.create_task(holder())
    await asyncio.sleep(0)
    landed = await refs.save(store, "sales", OTHER, if_rev=None, wait=True)
    await task
    assert landed.ok
    assert order == ["held", "released"]


async def test_a_draft_edit_during_the_compile_is_not_refused(store):
    """Steps 1-3 hold nothing: the lock is only taken for the write."""
    store.refuse = ""
    entered = []

    async def check(_store, ref):
        async with refs.held("sales"):
            entered.append(ref)
        return refs.Validation(compiled=True)

    landed = await refs.save(store, "sales", OTHER, if_rev=1, check=check)
    assert landed.ok and entered


# --- select ------------------------------------------------------------------------


TWO = {
    "cubes/shop/shop_orders.yml": (
        "cubes:\n  - name: shop_orders\n    sql_table: orders\n    data_source: shop\n"
        "    joins:\n      - name: shop_customers\n        relationship: many_to_one\n"
        '        sql: "{CUBE}.customer_id = {shop_customers.id}"\n'
    ),
    "cubes/shop/shop_customers.yml": (
        "cubes:\n  - name: shop_customers\n    sql_table: customers\n    data_source: shop\n"
    ),
    "cubes/shop/shop_regions.yml": (
        'cubes:\n  - name: shop_regions\n    sql: "SELECT * FROM {shop_customers.sql()}"\n'
        "    data_source: shop\n"
    ),
    "views/shop/shop_sales.yml": (
        "views:\n  - name: shop_sales\n    cubes:\n      - join_path: shop_orders.shop_customers\n"
        "        includes: '*'\n"
    ),
    "cubes/crm/crm_leads.yml": "cubes:\n  - name: crm_leads\n    sql_table: leads\n",
}


def test_everything_copies_every_file():
    assert refs.select(TWO) == (TWO, "")
    assert refs.select({})[1]


def test_whole_warehouses_copy_their_folders_and_nothing_else():
    files, refusal = refs.select(TWO, warehouses=["crm"])
    assert refusal == "" and list(files) == ["cubes/crm/crm_leads.yml"]
    assert "holds nothing of nope" in refs.select(TWO, warehouses=["crm", "nope"])[1]
    assert "was removed" in refs.select(TWO, warehouses=["crm"], removed={"crm"})[1]


def test_chosen_entities_must_bring_everything_they_name():
    refusal = refs.select(TWO, entities=["shop_sales", "shop_orders"])[1]
    # A view's join_path names both cubes; a join's target is needed too.
    assert "`shop_sales` names `shop_customers`" in refusal
    assert "`shop_orders` names `shop_customers`" in refusal
    # `{shop_customers.sql()}` in a SQL field is a reference like any other.
    assert "`shop_regions` names `shop_customers`" in refs.select(TWO, entities=["shop_regions"])[1]
    files, refusal = refs.select(TWO, entities=["shop_sales", "shop_orders", "shop_customers"])
    assert refusal == "" and set(files) == {
        "views/shop/shop_sales.yml",
        "cubes/shop/shop_orders.yml",
        "cubes/shop/shop_customers.yml",
    }


def test_chosen_entities_are_one_warehouses_and_exist():
    assert "one warehouse" in refs.select(TWO, entities=["shop_customers", "crm_leads"])[1]
    assert "does not define shop_nope" in refs.select(TWO, entities=["shop_nope"])[1]
    assert "was removed" in refs.select(TWO, entities=["crm_leads"], removed={"crm"})[1]
    assert "not both" in refs.select(TWO, warehouses=["crm"], entities=["crm_leads"])[1]


def test_named_by_ignores_cubes_own_globals():
    entity = definitions.read(TWO)[0]["shop_orders"]
    assert definitions.named_by(entity) == {"shop_customers"}


# --- core.refs: names, rows, the pointer ---------------------------------------------


@pytest.mark.parametrize("name", ["sales", "q4-forecast", "a"])
def test_a_ref_name_is_lowercase_letters_digits_and_hyphens(name):
    assert ref_rows.invalid_name(name) == ""


@pytest.mark.parametrize(
    "name", ["", "Sales", "-x", "has space", "a_b", "x" * 41, "check-1a2b3c4d", "probe-x"]
)
def test_an_unusable_ref_name_says_why(name):
    assert ref_rows.invalid_name(name)


def test_a_taken_name_is_refused():
    assert "already exists" in ref_rows.invalid_name("sales", {"main", "sales"})


@pytest.fixture
async def database():
    await db.create_tables()
    await connection.ensure()
    await connection.patch(store_url="http://store")


async def test_the_default_is_main_until_moved(database):
    assert await ref_rows.default() == MAIN
    await ref_rows.set_default("sales")
    assert await ref_rows.default() == "sales"


async def test_resolve_falls_back_to_main_for_a_gone_pointer(database, store):
    store.pointer = None
    await ref_rows.set_default("sales")
    assert await store.resolve("") == "sales"
    del store.refs["sales"]
    assert await store.resolve("") == MAIN


@pytest.mark.parametrize("name", ["check-1a2b3c4d", "nope"])
async def test_resolve_refuses_a_throwaway_or_unknown_ref(store, name):
    store.refs["check-1a2b3c4d"] = {}
    with pytest.raises(StoreError) as refused:
        await store.resolve(name)
    assert refused.value.missing


async def test_deleting_a_row_moves_its_chats_and_boards_to_the_default(database):
    from praxis.core import boards, transcript

    on = await transcript.create("q", "question", "sales")
    editor = await transcript.create("e", "model", "sales")
    board = await boards.create("Sales", "sales")
    await ref_rows.create("sales", label="Sales")
    assert await ref_rows.boards_on("sales", is_default=False) == 1
    assert await ref_rows.delete("sales") == 2
    assert (await transcript.get(on.id)).ref == ""
    assert (await boards.get(board.id)).ref == ""
    assert (await transcript.get(editor.id)).ref == "sales", "editor chats go with the ref"
    assert await ref_rows.get("sales") is None


async def test_a_label_is_written_for_a_ref_with_no_row(database):
    await ref_rows.update("sales", label="Sales")
    assert (await ref_rows.get("sales")).label == "Sales"
