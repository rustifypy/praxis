"""The portal's client for the model store. No store, no containers — respx answers.

The store has no bulk read; this is where that is hidden. A save is one request.
"""

import json

import httpx
import pytest
import respx

from praxis.core.deployment import Deployment
from praxis.modelstore import ModelStore, StoreError, open_store

URL = "http://store:8000"


@pytest.fixture
async def store():
    async with ModelStore(URL, "servicetok") as client:
        yield client


def ref_route(rev: int, ref: str = "main"):
    return respx.get(f"{URL}/refs/{ref}").mock(
        return_value=httpx.Response(200, json={"ref": ref, "rev": rev, "last_touch": 1.0})
    )


def model_routes(rev: int, files: dict, ref: str = "main"):
    """The tree, plus one route per file — which is what a read of the whole model costs."""
    listed = [{"path": path, "size": len(text), "modified": 0.0} for path, text in files.items()]
    tree = respx.get(f"{URL}/refs/{ref}/tree").mock(
        return_value=httpx.Response(200, json={"ref": ref, "rev": rev, "files": listed})
    )
    for path, text in files.items():
        respx.get(f"{URL}/refs/{ref}/files/{path}").mock(
            return_value=httpx.Response(200, text=text)
        )
    return tree


@respx.mock
async def test_every_call_carries_the_token(store):
    tree = model_routes(1, {})
    await store.files("main")
    assert tree.calls[0].request.headers["authorization"] == "Bearer servicetok"


@respx.mock
async def test_the_whole_model_is_one_listing_plus_one_read_per_file(store):
    model_routes(1, {"cubes/a.yml": "cubes: []\n", "views/b.yml": "views: []\n"})
    assert await store.files("main") == {"cubes/a.yml": "cubes: []\n", "views/b.yml": "views: []\n"}


@respx.mock
async def test_files_are_cached_so_a_read_does_not_pay_a_round_trip_per_turn(store):
    tree = model_routes(1, {"cubes/a.yml": "x"})
    first = await store.files("main")
    assert await store.files("main") == first
    assert tree.call_count == 1


@respx.mock
async def test_the_cache_is_the_process_s_so_another_session_sees_a_save(store):
    """A save through one session must not be followed by another reading the old model."""
    tree = model_routes(1, {"cubes/a.yml": "x"})
    await store.files("main")
    respx.put(f"{URL}/refs/main/model").mock(
        return_value=httpx.Response(200, json={"ref": "main", "rev": 2, "changed": True})
    )
    async with ModelStore(URL, "servicetok") as other:
        await other.put_model("main", {"cubes/a.yml": "y"}, if_rev=1)
    model_routes(2, {"cubes/a.yml": "y"})
    assert await store.files("main") == {"cubes/a.yml": "y"}
    assert tree.call_count == 2


@respx.mock
async def test_a_stale_cache_is_revalidated_against_the_rev_not_the_whole_model(store, monkeypatch):
    monkeypatch.setattr("praxis.modelstore.client.FILES_TTL_S", 0)
    tree = model_routes(1, {"cubes/a.yml": "x"})
    head = ref_route(1)

    await store.files("main")
    await store.files("main")
    assert tree.call_count == 1, "an unchanged rev must not refetch the model"
    assert head.call_count == 1


@respx.mock
async def test_a_moved_rev_refetches(store, monkeypatch):
    monkeypatch.setattr("praxis.modelstore.client.FILES_TTL_S", 0)
    model_routes(1, {"cubes/a.yml": "x"})
    ref_route(2)

    assert await store.files("main") == {"cubes/a.yml": "x"}
    model_routes(2, {"cubes/b.yml": "y"})
    assert await store.files("main") == {"cubes/b.yml": "y"}


@respx.mock
async def test_a_save_is_the_whole_model_in_one_request(store):
    route = respx.put(f"{URL}/refs/sales/model").mock(
        return_value=httpx.Response(
            200, json={"ref": "sales", "rev": 3, "changed": True, "created": False}
        )
    )
    put = await store.put_model("sales", {"cubes/a.yml": "x"}, if_rev=2)
    assert (put.rev, put.changed, put.created) == (3, True, False)
    assert json.loads(route.calls[0].request.content) == {
        "files": {"cubes/a.yml": "x"},
        "if_rev": 2,
    }


@respx.mock
async def test_an_older_store_is_explained_as_the_image_to_move(store):
    """A store image without the whole-model save answers 405; the fix is the image line."""
    respx.put(f"{URL}/refs/main/model").mock(
        return_value=httpx.Response(405, json={"detail": "Method Not Allowed"})
    )
    with pytest.raises(StoreError, match="MODELSTORE_IMAGE"):
        await store.put_model("main", {}, if_rev=1)


@respx.mock
async def test_validate_answers_cube_s_compile_error(store):
    respx.post(f"{URL}/refs/sales/validate").mock(
        return_value=httpx.Response(
            422, json={"ok": False, "error": {"error": "Compile errors: no such cube"}}
        )
    )
    ok, error, _ = await store.validate("sales")
    assert not ok and "no such cube" in error


@respx.mock
async def test_a_missing_ref_is_distinguishable_from_a_store_that_is_down(store):
    """One is a ref that was deleted; the other is an outage, and the editor has to say
    different things about them."""
    respx.get(f"{URL}/refs/gone").mock(
        return_value=httpx.Response(404, json={"error": "unknown ref: gone"})
    )
    with pytest.raises(StoreError) as caught:
        await store.rev("gone")
    assert caught.value.missing and "'gone' does not exist" in str(caught.value)

    respx.get(f"{URL}/refs/main").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(StoreError) as down:
        await store.rev("main")
    assert not down.value.missing


@respx.mock
async def test_the_stores_own_message_survives_rather_than_a_status_code(store):
    """The store answers `{"error": ...}` where FastAPI would say `detail`, and the reason has
    to reach the agent that tripped it."""
    respx.put(f"{URL}/refs/e/model").mock(
        return_value=httpx.Response(
            400, json={"error": "a model file lives under cubes/ or views/"}
        )
    )
    with pytest.raises(StoreError, match="lives under cubes/"):
        await store.put_model("e", {"notes/probe.txt": "x"}, if_rev=None)


@respx.mock
async def test_resolving_a_named_ref_asks_the_store_it_exists(store):
    ref_route(4, ref="sales")
    respx.get(f"{URL}/refs/gone").mock(
        return_value=httpx.Response(404, json={"error": "unknown ref: gone"})
    )
    assert await store.resolve("sales") == "sales"
    with pytest.raises(StoreError) as gone:
        await store.resolve("gone")
    assert gone.value.missing
    with pytest.raises(StoreError):
        await store.resolve("check-1a2b3c4d")


async def test_an_unconfigured_store_is_refused_before_a_request(monkeypatch):
    async def none():
        return Deployment()

    monkeypatch.setattr("praxis.modelstore.client.current", none)
    with pytest.raises(StoreError, match="no model store is configured"):
        await open_store()


@respx.mock
async def test_a_ref_is_gone_only_when_the_store_says_it_does_not_have_it(store):
    """`gone` is what lets something made on a deleted ref move to another, so it answers yes
    only to the store's own "no such ref": never for the default, never for an outage."""
    ref_route(3, "sales")
    respx.get(f"{URL}/refs/old").mock(return_value=httpx.Response(404, json={"detail": "no"}))
    respx.get(f"{URL}/refs/down").mock(side_effect=httpx.ConnectError("refused"))
    respx.get(f"{URL}/refs/busy").mock(return_value=httpx.Response(500, json={"detail": "x"}))

    assert await store.gone("old") is True
    assert await store.gone("sales") is False
    assert await store.gone("") is False
    assert await store.gone("down") is False
    assert await store.gone("busy") is False
