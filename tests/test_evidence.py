"""Where the pipeline stands, read off the model files rather than off `steps`.

The case that matters is a model this portal did not build — a copy from another deployment, a
colleague's ref, a deployment already serving thirteen cubes. `steps` is empty for all of them,
and a pipeline keyed on it would report a working model as unstarted.
"""

import pytest

from praxis.api.onboarding.controller import setup_steps, warehouse_view
from praxis.core.deployment import Deployment
from praxis.core.warehouses import Warehouse
from praxis.modelstore.definitions import Definition
from praxis.modelstore.modelgen import evidence
from praxis.modelstore.modelgen.evidence import STEPS

SHOP = Warehouse(
    key="shop",
    driver="postgres",
    description="Orders.",
    settings={"CUBEJS_DB_NAME": "chinook", "CUBEJS_DB_HOST": "db.internal"},
    secrets=["CUBEJS_DB_PASS"],
    state={"ref": "main", "bodies": {}},
)

BUILT = {"bodies": {"invoice": {}}, "enrichment": {}, "introspection": {"public": {}}}
"""What the steps leave behind, so `blocked` is not the thing under test."""


def model(cubes: dict[str, bool], views: tuple[str, ...] = ()) -> dict[str, Definition]:
    """`cubes` is name -> whether it carries a description."""
    out = {
        name: Definition(
            kind="cube",
            name=name,
            file=f"cubes/{name}.yml",
            body={"name": name} | ({"description": "A cube."} if described else {}),
        )
        for name, described in cubes.items()
    }
    for name in views:
        out[name] = Definition(kind="view", name=name, file=f"views/{name}.yml", body={})
    return out


# --- what the artefacts say --------------------------------------------------


def test_the_model_files_are_what_says_a_step_ran():
    found = evidence.of(model({"invoice": True, "track": False}, views=("sales",)), BUILT)
    assert found.done("read") and found.done("cubes")
    assert found.done("describe") and found.done("views")
    assert found.cubes == ("invoice", "track")
    assert found.described == ("invoice",)


def test_an_empty_model_has_nothing_done():
    found = evidence.of({}, {})
    assert not any(found.done(step) for step in STEPS)


def test_read_is_the_cached_introspection_and_not_a_recorded_run():
    """It caches a catalog rather than writing model files, so that catalog is its artefact."""
    assert not evidence.of({}, {}).done("read")
    assert evidence.of({}, {"introspection": {"public": {}}}).done("read")


def test_a_partly_described_model_still_counts_as_described():
    """Nobody re-describes a whole model to finish the last two, so one description is enough for
    the step to have run."""
    assert evidence.of(model({"a": True, "b": False, "c": False}), BUILT).done("describe")
    assert not evidence.of(model({"a": False, "b": False}), BUILT).done("describe")


# --- what holds a step up -----------------------------------------------------


def test_a_step_is_held_up_by_the_state_it_reads_not_by_a_recorded_tick():
    """Cubes on disk whose bodies are gone cannot be described — `steps.describe` reads those
    bodies, so offering it would fail on its inputs however complete the pipeline looks."""
    without = evidence.of(model({"a": False}), {"introspection": {"public": {}}})
    assert without.done("cubes")
    assert without.blocked("describe") == "cubes"
    assert evidence.of(model({"a": False}), BUILT).blocked("describe") == ""


def test_read_and_cubes_are_gated_by_nothing():
    """`read` is reachable on its own so the picker has something to show, and `cubes` reads the
    catalog itself when none is cached."""
    bare = evidence.of({}, {})
    assert bare.blocked("read") == "" and bare.blocked("cubes") == ""


def test_views_needs_the_decisions_describe_makes():
    assert evidence.of({}, {"bodies": {"a": {}}}).blocked("views") == "describe"
    assert evidence.of({}, BUILT).blocked("views") == ""


# --- what leaves the process -------------------------------------------------


def test_a_warehouse_carries_its_settings_and_only_a_secrets_name():
    """The warehouse page shows what it is set to; a secret has no value anywhere to show."""
    body = warehouse_view(SHOP, ["main"], {})
    assert body["settings"] == {"CUBEJS_DB_NAME": "chinook", "CUBEJS_DB_HOST": "db.internal"}
    assert body["set_keys"] == ["CUBEJS_DB_HOST", "CUBEJS_DB_NAME", "CUBEJS_DB_PASS"]
    assert body["secret_keys"] == ["CUBEJS_DB_PASS"]
    assert (body["built_on"], body["refs"], body["modelled"]) == ("main", ["main"], True)


def test_a_warehouse_without_a_label_is_called_by_its_key():
    assert warehouse_view(SHOP, [], {})["label"] == "shop"


def test_only_the_warehouses_own_entities_are_its_cubes():
    files = {
        "cubes/shop/shop_orders.yml": "cubes:\n  - name: shop_orders\n",
        "cubes/crm/crm_people.yml": "cubes:\n  - name: crm_people\n",
    }
    assert warehouse_view(SHOP, [], files)["cubes"] == ["shop_orders"]


def test_evidence_scoped_to_a_key_ignores_other_warehouses():
    both = model({"shop_a": True, "crm_b": True})
    assert evidence.of(both, BUILT, "shop").cubes == ("shop_a",)
    assert evidence.of(both, BUILT, "none").cubes == ()


# --- whether setup is finished -----------------------------------------------

WHOLE = Deployment(store_url="http://store", sandbox_url="http://box")


@pytest.fixture
def answering(monkeypatch):
    """A model chosen in the environment, with its key there too."""
    from praxis.core.config import settings

    monkeypatch.setattr(settings, "query_model", "openai:gpt-5.1")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")


def done(listed: list[dict]) -> dict[str, bool]:
    return {step["id"]: step["done"] for step in listed}


def test_the_steps_are_in_order_and_the_model_comes_first(answering):
    listed = setup_steps(WHOLE, True, evidence.of(model({"a": False}), BUILT))
    assert [step["id"] for step in listed] == [
        "model",
        "warehouse",
        "semantic",
        "sandbox",
        "data_model",
    ]
    assert all(done(listed).values())


def test_without_a_model_setup_is_not_finished_whatever_else_is_there():
    """Every later step needs it — the build most of all — so nothing else counts without it."""
    assert not done(setup_steps(WHOLE, True, evidence.of(model({"a": False}), BUILT)))["model"]


def test_cubes_and_not_views_finish_the_data_model(answering):
    """Enrichment is skippable in the wizard and reachable afterwards through the editor chat,
    so demanding it would trap someone in setup over work they chose not to do."""
    assert done(setup_steps(WHOLE, True, evidence.of(model({"a": False}), BUILT)))["data_model"]
    assert not done(setup_steps(WHOLE, True, evidence.of({}, BUILT)))["data_model"]


def test_a_model_without_a_sandbox_is_not_finished_setup(answering):
    """The sandbox step is required, which is the whole difference from `deployed`."""
    listed = done(setup_steps(Deployment(store_url="http://store"), True, evidence.of({}, {})))
    assert (listed["semantic"], listed["sandbox"]) == (True, False)


def test_before_any_warehouse_only_the_model_can_be_done(answering):
    listed = done(setup_steps(None, False, evidence.Evidence()))
    assert listed == {
        "model": True,
        "warehouse": False,
        "semantic": False,
        "sandbox": False,
        "data_model": False,
    }
