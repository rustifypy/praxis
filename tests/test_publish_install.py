"""`publish.install` — the check ref, which is what makes a rebuild non-destructive.

Re-running the cubes step used to unlink every `*.yml` in the served model and write the new
one over it, so a model Cube then refused left nothing running. Now the rebuild is saved to a
check ref nothing is querying, and `ref` is saved only once Cube has compiled it. No store and no
container: respx answers, and `check` is stubbed to be the verdict.
"""

import json
import re

import httpx
import pytest
import respx

from praxis.core.deployment import Deployment
from praxis.modelstore.modelgen import publish

URL = "http://store:8000"
FILES = {"cubes/album.yml": "cubes:\n- name: album\n"}


@pytest.fixture
def configured(monkeypatch):
    async def deployment():
        return Deployment(store_url=URL, store_token="w")

    monkeypatch.setattr("praxis.modelstore.client.current", deployment)


@pytest.fixture
def verdict(monkeypatch):
    """`check` is the only thing that decides, so the test sets it and watches the writes."""
    seen: dict = {}

    def compiles(compiled: bool):
        async def check(**kwargs):
            seen.update(kwargs)
            return publish.Validation(compiled=compiled, entities=["album"])

        monkeypatch.setattr(publish, "check", check)
        return seen

    return compiles


CHECK = r"check-[0-9a-f]{8}"


def routes(write_answer: httpx.Response | None = None):
    """The store as `install` uses it: two whole-model saves (the check ref, then the target)
    and one delete, so order can be asserted."""
    return {
        "check": respx.put(url__regex=rf"{URL}/refs/{CHECK}/model$").mock(
            return_value=write_answer
            or httpx.Response(
                200, json={"ref": "check", "rev": 1, "changed": True, "created": True}
            )
        ),
        "save": respx.put(f"{URL}/refs/main/model").mock(
            return_value=httpx.Response(200, json={"ref": "main", "rev": 3, "changed": True})
        ),
        "delete": respx.delete(url__regex=rf"{URL}/refs/{CHECK}$").mock(
            return_value=httpx.Response(204)
        ),
    }


@respx.mock
async def test_a_model_that_compiles_lands_on_its_ref(configured, verdict):
    seen = verdict(True)
    call = routes()

    result = await publish.install(FILES, ref="main")

    assert result.compiled and not result.rejected_at
    # Checked on a fresh throwaway ref, created holding exactly the model, never at main.
    assert re.fullmatch(CHECK, seen["ref"])
    sent = json.loads(call["check"].calls[0].request.content)
    assert sent == {"files": FILES, "if_rev": 0}
    # Then the whole model in one request: no merge, no per-file write.
    assert json.loads(call["save"].calls[0].request.content)["files"] == FILES
    assert call["delete"].call_count == 1


@respx.mock
async def test_a_model_cube_refuses_never_reaches_its_ref(configured, verdict):
    """The whole point. Nothing that answers a query has moved, and the rejected YAML is still
    readable at the ref the failure names."""
    seen = verdict(False)
    call = routes()

    result = await publish.install(FILES, ref="main")

    assert not result.compiled
    assert result.rejected_at == seen["ref"]
    assert not call["save"].called
    # Kept for reading; the sweep is what removes it.
    assert not call["delete"].called


@respx.mock
async def test_two_builds_never_share_a_check_ref(configured, verdict):
    seen = verdict(False)
    routes()
    first = (await publish.install(FILES, ref="main")).rejected_at
    second = (await publish.install(FILES, ref="main")).rejected_at
    assert first != second and seen["ref"] == second


@respx.mock
async def test_a_store_that_will_not_take_the_model_is_not_reported_as_a_compile_error(
    configured, verdict
):
    """A path the store refuses is a bug in what was emitted, and it has to arrive with the
    store's own reason rather than as "Cube rejected the model"."""
    verdict(True)
    routes(write_answer=httpx.Response(400, json={"error": "'cubes/a.txt' must be cubes/*.yml"}))
    with pytest.raises(Exception, match="cubes/a.txt"):
        await publish.install({"cubes/a.txt": "x"}, ref="main")


@respx.mock
async def test_a_clean_draft_of_the_ref_follows_the_build(configured, verdict):
    from praxis.modelstore.editing import drafts

    verdict(True)
    routes()
    drafts.sync("main", {"cubes/old.yml": "cubes: []\n"}, 2)
    await publish.install(FILES, ref="main")
    assert drafts.files("main") == FILES and drafts.origin_at("main").rev == 3


@respx.mock
async def test_a_dirty_draft_is_left_stale_rather_than_overwritten(configured, verdict):
    from praxis.modelstore.editing import drafts

    verdict(True)
    routes()
    drafts.sync("main", {"cubes/old.yml": "cubes: []\n"}, 2)
    drafts.save("main", "views/mine.yml", "views: []\n")
    await publish.install(FILES, ref="main")
    assert "views/mine.yml" in drafts.files("main")
    assert drafts.origin_at("main").rev == 2
