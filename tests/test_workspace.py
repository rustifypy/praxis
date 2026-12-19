"""The one path both the HTTP routes and the editor agent take to change a model file.

A fake store rather than a real one: what is being tested is that the gate runs before the save,
that a refusal never reaches the store, that Validate compiles without saving, and that Save
lands the whole draft in one request. The routes and tools on top are thin mappings from a
refusal to a status code or to prose, and are verified against a live deployment.

Cube is faked too (`FakeStore.refuse`, `FakeStore.served`): what is asserted is the shape around
the compile -- which ref it asks about, that the check ref is thrown away, and that a refusal
short-circuits before any of it.
"""

import pytest

from praxis.core.deployment import MAIN
from praxis.modelstore.catalog import Catalog
from praxis.modelstore.client import hidden
from praxis.modelstore.editing import drafts, workspace


@pytest.fixture(autouse=True)
def warehouse_keys(monkeypatch):
    """One warehouse, `shop`, which every entity here belongs to. Patched where `workspace`
    reads it, so no database is needed."""
    from praxis.modelstore.editing import workspace as door

    async def known():
        return {"shop"}

    async def removed():
        return set()

    monkeypatch.setattr(door.warehouses, "known_keys", known)
    monkeypatch.setattr(door.warehouses, "removed_keys", removed)


ALBUM = """cubes:
  - name: shop_album
    sql_table: public.album
    data_source: shop
    dimensions:
      - name: title
        sql: title
        type: string
    measures:
      - name: count
        type: count
"""

SALES = """views:
  - name: shop_sales
    cubes:
      - join_path: shop_album
        includes:
          - title
"""

# One more measure on the cube the ref already has: append-only, so this is the edit that passes.
ADDED = ALBUM + "      - name: titles\n        type: count_distinct\n        sql: title\n"

TILE = {
    "kind": "tile",
    "where": "Board",
    "title": "Titles",
    "query": {"measures": ["shop_album.titles"]},
}


def serving(files: dict[str, str]) -> Catalog:
    """What Cube would serve for these files, enough for impact: `shop_album.count`, and
    `shop_album.titles` when the file defines it."""
    measures = [{"name": "shop_album.count", "type": "count"}]
    if "titles" in files.get("cubes/shop/shop_album.yml", ""):
        measures.append({"name": "shop_album.titles", "type": "count"})
    return Catalog.from_meta(
        {"cubes": [{"name": "shop_album", "type": "cube", "measures": measures}]}
    )


@pytest.fixture
def store(model_store):
    model = {"cubes/shop/shop_album.yml": ALBUM}
    made = model_store(main=model, edit=dict(model))
    made.served = serving
    return made


async def edited(store, ref, write=None, delete=None):
    """Put a change in the draft, which is what the routes do before Save."""
    await workspace.ensure(store, ref)
    for path, text in (write or {}).items():
        drafts.save(ref, path, text)
    for path in delete or []:
        drafts.remove(ref, path)


async def saved(store, ref, write=None, delete=None, *, queries=(), force=False):
    await edited(store, ref, write, delete)
    return await workspace.deploy(store, ref, saved=list(queries), force=force)


def checks(store) -> list[str]:
    return [name for name in store.made if hidden(name)]


# --- resolving a path --------------------------------------------------------


def test_a_model_path_resolves_to_its_place_in_the_ref():
    relative, refused = workspace.resolve("cubes/shop/shop_album.yml")
    assert (relative, refused) == ("cubes/shop/shop_album.yml", "")


@pytest.mark.parametrize(
    "path",
    ["../../../../etc/passwd.yml", "/etc/passwd.yml", "cubes/../../escape.yml", ".git/config.yml"],
)
def test_a_path_leaving_the_model_is_refused(path):
    """A ref has no directory to escape from, but a path that tries is still not a model file —
    and the store would resolve it against its own tree."""
    relative, refused = workspace.resolve(path)
    assert relative == ""
    assert "cannot leave" in refused


def test_a_file_cube_would_ignore_is_refused():
    relative, refused = workspace.resolve("cubes/album.txt")
    assert relative == ""
    assert "silent no-op" in refused


def test_model_yaml_is_every_yml_and_nothing_else(store):
    store.refs["edit"]["views/shop/shop_sales.yml"] = SALES
    assert sorted(workspace.model_yaml(store.refs["edit"])) == [
        "cubes/shop/shop_album.yml",
        "views/shop/shop_sales.yml",
    ]


# --- every ref is editable ---------------------------------------------------


async def test_main_is_edited_and_deployed_like_any_ref(store):
    """A ref is an independent model, and main is one like any other."""
    verdict = await saved(store, MAIN, {"cubes/shop/shop_album.yml": ADDED})
    assert verdict.ok and verdict.deployed, verdict.reason
    assert "titles" in store.refs[MAIN]["cubes/shop/shop_album.yml"]


@pytest.mark.parametrize("name", ["check-1a2b3c4d", "probe-db1-0000ffff", ""])
async def test_a_throwaway_is_never_edited(store, name):
    outcome = await workspace.stage(store, name, {"cubes/shop/shop_album.yml": ADDED})
    assert (outcome.ok, outcome.kind) == (False, "ref")


# --- the gate, before the save ------------------------------------------------


async def test_a_whole_change_set_is_one_deploy(store):
    """A change spanning two files is one request: a model compiles whole or not at all, and a
    per-file loop is what leaves half a change behind on the second failure."""
    verdict = await saved(
        store, "edit", {"cubes/shop/shop_album.yml": ADDED, "views/shop/shop_sales.yml": SALES}
    )
    assert verdict.ok, verdict.reason
    assert [ref for ref, _ in store.puts if ref == "edit"] == ["edit"]
    assert store.revs["edit"] == 2


async def test_a_rewritten_sql_table_is_never_deployed(store):
    """Cubes are append-only against the ref as the draft read it. A save is the deploy, so
    refusing before it is what keeps the ref up, not a revert after."""
    verdict = await saved(
        store,
        "edit",
        {"cubes/shop/shop_album.yml": ALBUM.replace("public.album", "public.album_v2")},
    )
    assert (verdict.ok, verdict.kind) == (False, "rejected")
    assert store.refs["edit"]["cubes/shop/shop_album.yml"] == ALBUM
    assert store.puts == []


async def test_invalid_yaml_is_never_deployed(store):
    verdict = await saved(store, "edit", {"cubes/shop/shop_album.yml": "cubes: [oh: no: yes"})
    assert not verdict.ok
    assert store.refs["edit"]["cubes/shop/shop_album.yml"] == ALBUM


async def test_the_gate_is_against_the_ref_s_own_model(store):
    """What a ref already serves is frozen, whatever any other ref holds: a member `edit` added is
    then frozen on `edit`, and `main` without it does not unfreeze it."""
    assert (await saved(store, "edit", {"cubes/shop/shop_album.yml": ADDED})).ok
    back = await saved(store, "edit", {"cubes/shop/shop_album.yml": ALBUM})
    assert (back.ok, back.kind) == (False, "rejected")


async def test_deleting_a_cube_is_refused_and_the_file_survives(store):
    verdict = await saved(store, "edit", delete=["cubes/shop/shop_album.yml"])
    assert (verdict.ok, verdict.kind) == (False, "rejected")
    assert "cubes/shop/shop_album.yml" in store.refs["edit"]


async def test_a_view_may_be_deleted(store):
    store.refs["edit"]["views/shop/shop_sales.yml"] = SALES
    verdict = await saved(store, "edit", delete=["views/shop/shop_sales.yml"])
    assert verdict.ok, verdict.reason
    assert "views/shop/shop_sales.yml" not in store.refs["edit"]


async def test_deleting_what_is_not_there_says_so(store):
    """Asked of `stage` rather than of a save: a draft cannot be dirty with the deletion of a file
    it never had, so the only caller that can name one is the agent proposing it."""
    await workspace.ensure(store, "edit")
    outcome = await workspace.stage(store, "edit", delete=["views/nope.yml"])
    assert (outcome.ok, outcome.kind) == (False, "missing")


async def test_a_store_that_does_not_answer_is_a_refusal_and_not_an_exception(store):
    """Both callers turn a verdict into a status code or into prose for the agent; an exception
    escaping here would 500 the route and kill the turn."""
    await edited(store, "edit", {"cubes/shop/shop_album.yml": ADDED})
    store.fail = "the store did not answer"
    verdict = await workspace.deploy(store, "edit", saved=[])
    assert (verdict.ok, verdict.kind) == (False, "store")
    assert "did not answer" in verdict.reason


# --- save ----------------------------------------------------------------------


async def test_a_clean_draft_deploys_nothing(store):
    verdict = await saved(store, "edit")
    assert verdict.ok and not verdict.deployed
    assert store.puts == []


async def test_a_deploy_compiles_on_a_check_ref_then_lands_and_deletes_it(store):
    verdict = await saved(store, "edit", {"cubes/shop/shop_album.yml": ADDED})
    assert verdict.ok and verdict.deployed and verdict.rev == 2
    [check] = checks(store)
    assert store.puts[0] == (check, 0), "the check ref is created by one request"
    assert store.puts[-1] == ("edit", 1), "the ref is saved at the rev the draft read"
    assert store.dropped == [check]
    # The draft now is the ref: nothing shows as changed.
    assert not drafts.changes("edit").dirty
    assert drafts.origin_at("edit").rev == 2


async def test_a_model_cube_refuses_leaves_the_ref_alone(store):
    store.refuse = "Compile errors: no such member"
    verdict = await saved(store, "edit", {"cubes/shop/shop_album.yml": ADDED})
    assert (verdict.ok, verdict.kind, verdict.deployed) == (False, "rejected", False)
    assert "no such member" in verdict.compile_error
    assert store.revs["edit"] == 1
    assert store.dropped == checks(store), "the check ref goes even on a refusal"
    assert drafts.changes("edit").dirty, "the edit stays in the draft"


async def test_newly_broken_queries_refuse_the_deploy_unless_forced(store):
    """A tile reading `shop_album.titles` works today on a ref that has it; a save dropping it would
    break the tile, so it is refused until someone chooses **Save anyway**."""
    store.refs["edit"]["cubes/shop/shop_album.yml"] = ADDED
    store.refs["edit"]["views/shop/shop_sales.yml"] = SALES
    await workspace.ensure(store, "edit")
    drafts.save("edit", "cubes/shop/shop_album.yml", ADDED)
    drafts.remove("edit", "views/shop/shop_sales.yml")
    # Dropping the view is allowed by the gate; pretend Cube then stops serving `shop_album.titles`.
    store.served = lambda files: serving({} if "views/shop/shop_sales.yml" not in files else files)

    refused = await workspace.deploy(store, "edit", saved=[TILE])
    assert (refused.ok, refused.kind) == (False, "broken")
    assert [b.title for b in refused.broken.broken] == ["Titles"]
    assert store.revs["edit"] == 1

    forced = await workspace.deploy(store, "edit", saved=[TILE], force=True)
    assert forced.ok and forced.deployed


async def test_a_query_broken_before_the_deploy_does_not_refuse_it(store):
    """Only newly broken counts: a tile already failing on this ref is not this save's doing."""
    verdict = await saved(store, "edit", {"views/shop/shop_sales.yml": SALES}, queries=[TILE])
    assert verdict.ok and verdict.deployed, verdict.reason


async def test_a_stale_dirty_draft_is_refused_and_keeps_its_edits(store):
    await edited(store, "edit", {"cubes/shop/shop_album.yml": ADDED})
    await store.put_model(
        "edit", {"cubes/shop/shop_album.yml": ALBUM, "views/shop/shop_sales.yml": SALES}, if_rev=1
    )

    verdict = await workspace.deploy(store, "edit", saved=[])
    assert (verdict.ok, verdict.kind) == (False, "stale")
    assert "changed since you opened it" in verdict.reason
    assert "titles" in drafts.read("edit", "cubes/shop/shop_album.yml")


async def test_a_deploy_whose_answer_was_lost_is_re_synced_not_refused(store):
    """The store took the draft but the answer never came back: the ref already *is* the draft,
    so the retry re-syncs and says it is saved."""
    await edited(store, "edit", {"cubes/shop/shop_album.yml": ADDED})
    await store.put_model("edit", {"cubes/shop/shop_album.yml": ADDED}, if_rev=1)

    verdict = await workspace.deploy(store, "edit", saved=[])
    assert verdict.ok and verdict.deployed
    assert drafts.origin_at("edit").rev == 2
    assert not drafts.changes("edit").dirty


# --- validate: a compile, nothing saved -----------------------------------------


async def test_validate_compiles_on_a_throwaway_ref_and_deploys_nothing(store):
    verdict = await workspace.validate(
        store, "edit", {"cubes/shop/shop_album.yml": ADDED}, saved=[]
    )
    assert (verdict.ok, verdict.compiled) == (True, True)
    [check] = checks(store)
    assert store.refs.get(check) is None and store.dropped == [check]
    assert store.refs["edit"]["cubes/shop/shop_album.yml"] == ALBUM
    assert [ref for ref, _ in store.puts] == [check]


async def test_a_gate_refusal_never_reaches_cube(store):
    """Tiers 1-2 first, so a rejected change set costs no ref and no compile."""
    verdict = await workspace.validate(
        store,
        "edit",
        {"cubes/shop/shop_album.yml": ALBUM.replace("public.album", "public.album_v2")},
        saved=[],
    )
    assert (verdict.ok, verdict.kind) == (False, "rejected")
    assert store.made == []


async def test_validate_reports_breakage_without_refusing(store):
    store.refs["edit"]["cubes/shop/shop_album.yml"] = ADDED
    verdict = await workspace.validate(
        store, "edit", {"cubes/shop/shop_album.yml": ADDED}, saved=[TILE]
    )
    assert verdict.ok
    assert verdict.broken is not None and verdict.broken.ok


async def test_two_validates_never_compile_on_one_ref(store):
    await workspace.validate(store, "edit", {"cubes/shop/shop_album.yml": ADDED}, saved=[])
    await workspace.validate(store, "edit", {"cubes/shop/shop_album.yml": ADDED}, saved=[])
    first, second = checks(store)
    assert first != second


# --- sweep: throwaways a crash left behind ------------------------------------


async def test_the_sweep_takes_old_throwaways_and_keeps_the_newest_check(store):
    now = 10_000.0
    old, older, kept, young = (
        "check-00000001",
        "probe-db1-00000002",
        "check-00000003",
        "probe-0000000a",
    )
    ages = [(old, now - 900), (older, now - 3000), (kept, now - 700), (young, now - 60)]
    for name, touched in ages:
        store.refs[name] = {}
        store.touched[name] = touched
    store.touched["edit"] = now - 99_999

    swept = await workspace.sweep(store, now=now)

    # The newest check ref is a rejected build's, kept for reading whatever its age; a young
    # one may still be in use; a person's ref is never a throwaway.
    assert sorted(swept) == sorted([old, older])
    assert kept in store.refs and young in store.refs and "edit" in store.refs


async def test_the_sweep_drops_a_swept_ref_s_draft(store):
    name = "check-0000000b"
    store.refs[name] = {"cubes/shop/shop_album.yml": ALBUM}
    store.touched[name] = 0.0
    store.refs["check-0000000c"] = {}
    store.touched["check-0000000c"] = 1.0
    await workspace.ensure(store, name)
    assert drafts.exists(name)
    await workspace.sweep(store, now=10_000.0)
    assert not drafts.exists(name)


# --- the draft and the ref it is a copy of -----------------------------------


async def test_deleting_a_ref_takes_its_working_copy_with_it(store):
    """The two must not come apart: a draft outliving its ref would let a reused name resurrect
    the deleted one."""
    await workspace.ensure(store, "edit")
    drafts.save("edit", "views/shop/shop_sales.yml", SALES)
    assert drafts.exists("edit")

    await workspace.forget(store, "edit")
    assert not drafts.exists("edit")
    assert "edit" not in store.refs


async def test_a_recreated_ref_is_never_read_through_the_old_draft(store):
    """Deleted and created again under the same name, a ref continues its rev numbers, so a
    clean draft of the old one is re-read rather than trusted."""
    await workspace.ensure(store, "edit")
    drafts.drop("edit")  # what `forget` does, minus the store
    await workspace.ensure(store, "edit")
    await store.delete_ref("edit")
    await store.put_model(
        "edit", {"cubes/shop/shop_album.yml": ALBUM, "views/shop/shop_sales.yml": SALES}, if_rev=0
    )

    await workspace.ensure(store, "edit")
    assert "views/shop/shop_sales.yml" in drafts.files("edit")
    assert not drafts.changes("edit").dirty


async def test_a_clean_draft_is_re_read_when_the_ref_has_moved(store):
    await workspace.ensure(store, "edit")
    assert "views/shop/shop_sales.yml" not in drafts.files("edit")

    # The store moves without this machine doing it: a build, or another save.
    await store.put_model(
        "edit", {"cubes/shop/shop_album.yml": ALBUM, "views/shop/shop_sales.yml": SALES}, if_rev=1
    )

    await workspace.ensure(store, "edit")
    assert "views/shop/shop_sales.yml" in drafts.files("edit")


async def test_a_dirty_draft_is_left_alone_when_the_ref_has_moved(store):
    """Staleness is reported, never resolved here — re-reading would discard the edit."""
    await workspace.ensure(store, "edit")
    drafts.save("edit", "cubes/shop/shop_album.yml", ADDED)

    await store.put_model(
        "edit", {"cubes/shop/shop_album.yml": ALBUM, "views/shop/shop_sales.yml": SALES}, if_rev=1
    )

    await workspace.ensure(store, "edit")
    assert "titles" in drafts.read("edit", "cubes/shop/shop_album.yml"), "the local edit survived"
    assert drafts.changes("edit").dirty


# --- grounding travels with the model ----------------------------------------

RULE = "---\ntype: always\n---\nCount albums, never tracks.\n"
CERTIFIED = (
    '---\nuser_request: how many titles\n---\n```json\n{"measures": ["shop_album.titles"]}\n```\n'
)


async def test_a_grounding_file_is_deployed_with_the_model(store):
    """A ref is deployed whole, and its grounding is part of it."""
    verdict = await saved(store, "edit", {"grounding/rules/albums.md": RULE})
    assert verdict.ok and verdict.deployed, verdict.reason
    assert store.refs["edit"]["grounding/rules/albums.md"] == RULE
    assert store.refs["edit"]["cubes/shop/shop_album.yml"] == ALBUM


async def test_a_deployed_grounding_file_is_not_a_change_on_the_next_open(store):
    await saved(store, "edit", {"grounding/rules/albums.md": RULE})
    assert not drafts.changes("edit").dirty
    again = await workspace.deploy(store, "edit", saved=[])
    assert again.ok and not again.deployed, "an unchanged draft deploys nothing"


async def test_a_badly_formed_grounding_file_is_a_warning_and_still_deploys(store):
    verdict = await saved(store, "edit", {"grounding/skills/albums.md": "No description."})
    assert verdict.ok and verdict.deployed
    assert any("needs a description" in warning for warning in verdict.warnings)


async def test_a_certified_query_the_model_cannot_answer_warns_and_deploys(store):
    """`shop_album.titles` is not served until ADDED defines it."""
    verdict = await saved(store, "edit", {"grounding/certified_queries/titles.md": CERTIFIED})
    assert verdict.ok and verdict.deployed, "a broken certified query never refuses a deploy"
    assert any(
        "certified query 'titles'" in w and "shop_album.titles" in w for w in verdict.warnings
    )


async def test_a_certified_query_the_model_answers_says_nothing(store):
    verdict = await saved(
        store,
        "edit",
        {"cubes/shop/shop_album.yml": ADDED, "grounding/certified_queries/titles.md": CERTIFIED},
    )
    assert verdict.ok and not [w for w in verdict.warnings if "certified" in w]


async def test_validate_flags_a_certified_query_and_deploys_nothing(store):
    await edited(store, "edit", {"grounding/certified_queries/titles.md": CERTIFIED})
    verdict = await workspace.validate(store, "edit", saved=[])
    assert verdict.ok and not verdict.deployed
    assert any("certified query 'titles'" in w for w in verdict.warnings)
    assert "grounding/certified_queries/titles.md" not in store.refs["edit"]
