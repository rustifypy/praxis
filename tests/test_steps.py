"""`steps.action` — the one dispatcher every caller of a step goes through.

No containers and no model calls: the steps are stubbed. What is under test is the behaviour
that belongs here rather than in each caller, and would drift if it were duplicated — the
order rule, the ref rule, and what a failure leaves in the database.
"""

import pytest

from praxis.core import db, warehouses
from praxis.core.warehouses import Warehouse
from praxis.modelstore.modelgen import steps
from praxis.modelstore.modelgen.steps import StepFailed

KEY = "shop"


async def recorded() -> dict:
    found = await warehouses.get(KEY)
    assert found is not None
    return found.steps


@pytest.fixture
async def store():
    await db.create_tables()
    await warehouses.add(Warehouse(key=KEY, driver="postgres", credentials={"x": "1"}))


@pytest.fixture(autouse=True)
def no_store(monkeypatch, model_store, opening):
    """The model comes from the store over HTTP, and these tests are about the dispatcher: an
    empty `main`, which is the default ref."""
    empty = model_store(main={})
    monkeypatch.setattr(steps, "open_store", opening(empty))
    return empty


async def test_an_unknown_action_is_refused():
    with pytest.raises(StepFailed, match="unknown action"):
        await steps.action("enrich", key=KEY)


async def test_a_warehouse_that_does_not_exist_or_is_going_is_not_built(store):
    with pytest.raises(StepFailed, match="no warehouse 'nope'"):
        await steps.action("cubes", key="nope")
    async with db.connect() as conn:
        await conn.execute(db.warehouses.update().values(removing=1))
    with pytest.raises(StepFailed, match="being removed"):
        await steps.action("cubes", key=KEY)


async def test_a_step_cannot_run_before_the_one_it_depends_on(store):
    """Enforced here, not in the browser — the browser is advice, not a guarantee."""
    with pytest.raises(StepFailed, match="run cubes first"):
        await steps.action("describe", key=KEY)
    await warehouses.save_state(KEY, {"bodies": {"a": {}}})
    with pytest.raises(StepFailed, match="run describe first"):
        await steps.action("views", key=KEY)


async def test_read_is_reachable_without_any_step_and_records_none(store, monkeypatch):
    """`read` produces the catalog the picker needs, so it is not one of the four rows."""

    async def fake_read(key, report=None):
        return {"schemas": [{"schema": "public", "tables": 3}]}

    monkeypatch.setattr(steps, "introspect", fake_read)
    result = await steps.action("read", key=KEY)
    assert result.summary["schemas"][0]["tables"] == 3
    assert await recorded() == {}, "read has no row in the panel"


async def test_a_failing_step_is_recorded_before_it_is_re_raised(store, monkeypatch):
    """Recorded here and not by the route, so a failure outside the portal records it too."""

    async def boom(*args, **kwargs):
        raise StepFailed("Cube rejected the model")

    monkeypatch.setattr(steps, "cubes", boom)

    with pytest.raises(StepFailed, match="Cube rejected"):
        await steps.action("cubes", key=KEY)

    record = (await recorded())["cubes"]
    assert record["status"] == "error"
    assert record["error"] == "Cube rejected the model"
    assert record["finished_at"] > 0


async def test_a_ref_saved_during_the_build_fails_the_step_rather_than_being_overwritten(
    store, monkeypatch
):
    async def moved(*args, **kwargs):
        raise steps.publish.Moved("'main' was saved while this build ran")

    monkeypatch.setattr(steps, "cubes", moved)
    with pytest.raises(StepFailed, match="saved while this build ran"):
        await steps.action("cubes", key=KEY)
    assert (await recorded())["cubes"]["status"] == "error"


async def test_a_failing_read_records_nothing(store, monkeypatch):
    """It has no step row to mark, and inventing one would break `save_step`."""

    async def boom(key, report=None):
        raise StepFailed("no schemas")

    monkeypatch.setattr(steps, "introspect", boom)
    with pytest.raises(StepFailed):
        await steps.action("read", key=KEY)
    assert await recorded() == {}


async def test_a_stage_action_does_not_run_is_refused_rather_than_run_as_views(store, monkeypatch):
    """`STAGES` is what the membership check accepts, so a name added there with no branch in
    the dispatch has to be refused rather than fall through to whichever step is last."""
    monkeypatch.setattr(steps, "STAGES", (*steps.STAGES, "publish"))
    with pytest.raises(StepFailed, match="stage `action` does not run"):
        await steps.action("publish", key=KEY)


def test_a_rejected_model_is_named_where_it_can_still_be_read():
    """`install` leaves a model Cube refused on its check ref and the target ref alone, so
    the failure has somewhere to point. Quoting the compile error alone would send someone
    looking for YAML that is not in the model being served."""
    refused = steps.publish.Validation(
        compile_error="Unexpected YAML key", rejected_at="check-1a2b3c4d"
    )
    message = steps._rejected("the model", refused)
    assert "Unexpected YAML key" in message and "'check-1a2b3c4d'" in message
    assert "has not changed" in message
    # Nothing to point at when the store never got as far as a check ref.
    assert "check-" not in steps._rejected("the model", steps.publish.Validation())


def stubbed(monkeypatch, order: list[str]) -> None:
    def stub(name):
        async def call(*args, **kwargs):
            order.append(name)
            return {} if name == "read" else steps.StepResult()

        return call

    for name in ("cubes", "describe", "views"):
        monkeypatch.setattr(steps, name, stub(name))
    monkeypatch.setattr(steps, "introspect", stub("read"))


async def test_generate_runs_the_actions_in_order(store, monkeypatch):
    order: list[str] = []
    stubbed(monkeypatch, order)
    # The order rule reads the state each step needs, and the stubs never write it.
    await warehouses.save_state(
        KEY, {"introspection": {"public": {}}, "bodies": {"a": {}}, "enrichment": {}}
    )

    await steps.generate(KEY, enrich=True)
    assert order == ["read", "cubes", "describe", "views"]


async def test_generate_stops_before_the_llm_steps_without_enrich(store, monkeypatch):
    order: list[str] = []
    stubbed(monkeypatch, order)

    await steps.generate(KEY)
    assert order == ["read", "cubes"]


async def test_a_stage_runs_against_the_ref_it_is_given(store, monkeypatch, no_store):
    """A build targets one ref, resolved once; `''` is the default."""
    seen = []

    async def cubes(*args, ref, **kwargs):
        seen.append(ref)
        return steps.StepResult()

    monkeypatch.setattr(steps, "cubes", cubes)
    no_store.refs["sales"] = {}
    await steps.action("cubes", key=KEY, ref="sales")
    no_store.pointer = "sales"
    await steps.action("cubes", key=KEY)
    assert seen == ["sales", "sales"]


async def test_a_later_stage_runs_only_where_cubes_installed_it(store, monkeypatch, no_store):
    """`describe` and `views` build on what `cubes` installed, so running one on another ref
    would describe cubes that are not there. Starting again with `cubes` is always allowed,
    and a ref deleted since counts as none."""
    monkeypatch.setattr(steps, "describe", lambda *a, **k: _done())
    no_store.refs["sales"] = {}
    await warehouses.save_state(KEY, {"bodies": {"a": {}}, "ref": "sales"})

    with pytest.raises(StepFailed, match="last built on 'sales'"):
        await steps.action("describe", key=KEY, ref="main")
    await steps.action("describe", key=KEY, ref="sales")

    del no_store.refs["sales"]
    await steps.action("describe", key=KEY, ref="main")


async def _done() -> steps.StepResult:
    return steps.StepResult()


async def test_the_schema_defaults_to_the_drivers_own(store, monkeypatch):
    seen = []

    async def cubes(warehouse, schema, *args, **kwargs):
        seen.append(schema)
        return steps.StepResult()

    monkeypatch.setattr(steps, "cubes", cubes)
    await steps.action("cubes", key=KEY)
    await steps.action("cubes", key=KEY, schema="sales")
    assert seen == ["public", "sales"]
