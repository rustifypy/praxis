"""`publish.install` — the check ref, which is what makes a rebuild non-destructive, and the
scope, which is what lets one warehouse be rebuilt without touching another.

Re-running the cubes step used to unlink every `*.yml` in the served model and write the new
one over it, so a model Cube then refused left nothing running. Now the rebuild is saved to a
check ref nothing is querying, and the ref is saved only once Cube has compiled it. No store and
no container: a fake store holds the refs, and `check` is stubbed to be the verdict.
"""

import re

import pytest

from praxis.modelstore.editing import drafts
from praxis.modelstore.modelgen import publish

ALBUM = "cubes/shop/shop_album.yml"
FILES = {ALBUM: "cubes:\n- name: shop_album\n"}
OTHER = {"cubes/crm/crm_people.yml": "cubes:\n- name: crm_people\n"}
CHECK = r"check-[0-9a-f]{8}"


@pytest.fixture
def store(monkeypatch, model_store, opening):
    held = model_store(
        main={"cubes/shop/shop_old.yml": "cubes:\n- name: shop_old\n", **OTHER}, sales={}
    )
    monkeypatch.setattr(publish, "open_store", opening(held))
    return held


@pytest.fixture
def verdict(monkeypatch):
    """`check` is the only thing that decides, so the test sets it and watches the writes."""
    seen: dict = {}

    def compiles(compiled: bool, meanwhile=None):
        async def check(**kwargs):
            seen.update(kwargs)
            if meanwhile:
                await meanwhile()
            return publish.Validation(compiled=compiled, entities=["shop_album"])

        monkeypatch.setattr(publish, "check", check)
        return seen

    return compiles


async def test_a_model_that_compiles_replaces_only_its_warehouses_folders(store, verdict):
    seen = verdict(True)

    result = await publish.install(FILES, scope="shop", ref="main")

    assert result.compiled and not result.rejected_at
    # Checked on a fresh throwaway ref, which is deleted afterwards, never at main.
    assert re.fullmatch(CHECK, seen["ref"])
    assert seen["scope"] == "shop"
    assert seen["ref"] in store.dropped
    # The other warehouse is untouched, and the old build of this one is gone.
    assert store.refs["main"] == {**OTHER, **FILES}


async def test_an_empty_set_removes_one_warehouse(store, verdict):
    verdict(True)
    await publish.install({}, scope="shop", ref="main")
    assert store.refs["main"] == OTHER


async def test_another_ref_is_never_touched(store, verdict):
    verdict(True)
    await publish.install(FILES, scope="shop", ref="sales")
    assert store.refs["sales"] == FILES
    assert "cubes/shop/shop_old.yml" in store.refs["main"]


async def test_a_model_cube_refuses_never_reaches_its_ref(store, verdict):
    """The whole point. Nothing that answers a query has moved, and the rejected YAML is still
    readable at the ref the failure names."""
    seen = verdict(False)
    before = dict(store.refs["main"])

    result = await publish.install(FILES, scope="shop", ref="main")

    assert not result.compiled
    assert result.rejected_at == seen["ref"]
    assert store.refs["main"] == before
    # Kept for reading; the sweep is what removes it.
    assert seen["ref"] in store.refs


async def test_two_builds_never_share_a_check_ref(store, verdict):
    seen = verdict(False)
    first = (await publish.install(FILES, scope="shop", ref="main")).rejected_at
    second = (await publish.install(FILES, scope="shop", ref="main")).rejected_at
    assert first != second and seen["ref"] == second


async def test_a_save_landing_during_the_build_is_not_overwritten(store, verdict):
    """The other warehouses' files were read before the check; a save in between would be lost
    if the build wrote what it read."""

    async def someone_saves():
        await store.put_model("main", {**store.refs["main"], "views/crm/crm_v.yml": "v"}, if_rev=1)

    verdict(True, meanwhile=someone_saves)
    with pytest.raises(publish.Moved, match="saved while this build ran"):
        await publish.install(FILES, scope="shop", ref="main")
    assert "views/crm/crm_v.yml" in store.refs["main"]


async def test_a_clean_draft_of_the_ref_follows_the_build(store, verdict):
    verdict(True)
    drafts.sync("main", dict(store.refs["main"]), 1)
    await publish.install(FILES, scope="shop", ref="main")
    assert drafts.files("main") == {**OTHER, **FILES}
    assert drafts.origin_at("main").rev == 2


async def test_a_draft_keeps_its_edits_in_other_warehouses_folders(store, verdict):
    verdict(True)
    drafts.sync("main", dict(store.refs["main"]), 1)
    drafts.save("main", "views/crm/crm_mine.yml", "views: []\n")
    await publish.install(FILES, scope="shop", ref="main")
    assert "views/crm/crm_mine.yml" in drafts.files("main")
    assert "cubes/shop/shop_old.yml" not in drafts.files("main")
    # It was at the ref's rev, so it moves with it and the edit saves normally afterwards.
    assert drafts.origin_at("main").rev == 2
    assert drafts.changes("main").write == {"views/crm/crm_mine.yml": "views: []\n"}


async def test_a_draft_already_behind_stays_stale(store, verdict):
    """Its edits were made against an older model; re-stamping it would let them overwrite
    whatever landed in between."""
    verdict(True)
    drafts.sync("main", dict(store.refs["main"]), 0)
    await publish.install(FILES, scope="shop", ref="main")
    assert drafts.origin_at("main").rev == 0
