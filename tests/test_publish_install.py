"""`publish.install` — the check ref, which is what makes a rebuild non-destructive.

Re-running the cubes step used to unlink every `*.yml` in the served model and write the new
one over it, so a model Cube then refused left nothing running. Now the rebuild is a commit on
a ref nothing is querying, and `ref` moves only once Cube has compiled it. No store and no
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


def routes(
    carries: dict | None = None,
    write_answer: httpx.Response | None = None,
):
    """The store as `install` uses it, and the calls back so order can be asserted.

    A replace is a listing, one write per file, and one commit — the store takes no bulk write,
    so `carries` is what the check ref already holds and therefore what has to be removed.
    """
    listed = [{"path": p, "size": 1, "modified": 0.0} for p in carries or {}]
    respx.get(url__regex=rf"{URL}/refs/{CHECK}/tree$").mock(
        return_value=httpx.Response(200, json={"ref": "check", "rev": 1, "files": listed})
    )
    respx.get(url__regex=rf"{URL}/refs/{CHECK}$").mock(
        return_value=httpx.Response(200, json={"ref": "check", "sha": "aaa", "rev": 1})
    )
    return {
        "delete": respx.delete(url__regex=rf"{URL}/refs/{CHECK}$").mock(
            return_value=httpx.Response(204)
        ),
        "create": respx.post(f"{URL}/refs").mock(
            return_value=httpx.Response(201, json={"ref": "check", "sha": "aaa", "rev": 1})
        ),
        "replace": respx.put(url__regex=rf"{URL}/refs/{CHECK}/files/").mock(
            return_value=write_answer
            or httpx.Response(200, json={"ref": "check", "rev": 2, "changed": True})
        ),
        "commit": respx.post(url__regex=rf"{URL}/refs/{CHECK}/commit$").mock(
            return_value=httpx.Response(200, json={"ref": "check", "sha": "bbb", "files": []})
        ),
        "merge": respx.post(url__regex=rf"{URL}/refs/{CHECK}/merge$").mock(
            return_value=httpx.Response(200, json={"ref": "main", "sha": "ccc", "rev": 3})
        ),
    }


@respx.mock
async def test_a_model_that_compiles_lands_on_main(configured, verdict):
    seen = verdict(True)
    call = routes()

    result = await publish.install(FILES, message="cubes — 1 cube")

    assert result.compiled and not result.rejected_at
    assert call["create"].called and call["replace"].called
    # Checked on a fresh throwaway ref, never at main: main is what everything else queries.
    assert re.fullmatch(CHECK, seen["ref"])
    assert json.loads(call["create"].calls[0].request.content)["name"] == seen["ref"]
    assert call["merge"].calls[0].request.url.path == f"/refs/{seen['ref']}/merge"
    # Deleted once, on the way out.
    assert call["delete"].call_count == 1


@respx.mock
async def test_a_model_cube_refuses_never_reaches_main(configured, verdict):
    """The whole point. Nothing that answers a query has moved, and the rejected YAML is still
    readable at the ref the failure names."""
    seen = verdict(False)
    call = routes()

    result = await publish.install(FILES)

    assert not result.compiled
    assert result.rejected_at == seen["ref"]
    assert not call["merge"].called
    # Kept for reading; the sweep is what removes it.
    assert not call["delete"].called


@respx.mock
async def test_two_builds_never_share_a_check_ref(configured, verdict):
    seen = verdict(False)
    routes()
    first = (await publish.install(FILES)).rejected_at
    second = (await publish.install(FILES)).rejected_at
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
        await publish.install({"cubes/a.txt": "x"})
