"""The edit gate — tiers 1-2, so no container and no model calls."""

from copy import deepcopy

import yaml

from praxis.modelstore.editing import edits

KEYS = {"shop"}

ALBUM = {
    "name": "shop_album",
    "sql_table": "public.album",
    "data_source": "shop",
    "measures": [{"name": "count", "type": "count"}],
    "dimensions": [
        {"name": "album_id", "sql": "album_id", "type": "number", "primary_key": True},
        {"name": "title", "sql": "title", "type": "string"},
    ],
    "joins": [
        {
            "name": "shop_artist",
            "sql": "{CUBE}.artist_id = {shop_artist}.artist_id",
            "relationship": "many_to_one",
        }
    ],
}
CATALOG = {
    "name": "shop_catalog",
    "cubes": [{"join_path": "shop_album", "includes": ["title", "count"]}],
}

CUBE = "cubes/shop/shop_album.yml"
VIEW = "views/shop/shop_catalog.yml"


def base() -> dict[str, str]:
    return {
        CUBE: yaml.safe_dump({"cubes": [deepcopy(ALBUM)]}, sort_keys=False),
        VIEW: yaml.safe_dump({"views": [deepcopy(CATALOG)]}, sort_keys=False),
    }


def check(before: dict[str, str], after: dict[str, str], removed=frozenset()) -> edits.EditResult:
    return edits.check(before, after, KEYS, set(removed))


def cube_file(body: dict) -> str:
    return yaml.safe_dump({"cubes": [body]}, sort_keys=False)


def view_file(body: dict) -> str:
    return yaml.safe_dump({"views": [body]}, sort_keys=False)


def with_cube(body: dict, files: dict[str, str] | None = None) -> dict[str, str]:
    """`base()` with album replaced by `body`."""
    out = files or base()
    out[CUBE] = yaml.safe_dump({"cubes": [body]}, sort_keys=False)
    return out


# --- tier 1 -------------------------------------------------------------------


def test_unchanged_model_passes():
    assert check(base(), base()).ok


def test_invalid_yaml_is_refused():
    result = check(base(), {**base(), CUBE: "cubes:\n- name: [\n"})
    assert not result.ok
    assert "not valid YAML" in result.errors[0]


def test_a_stray_top_level_key_is_refused():
    """The probe.yml disaster: Cube compiles every *.yml under the mount, and one file it
    refuses takes the whole source to zero cubes."""
    result = check(base(), {**base(), "cubes/probe.yml": "name: a saved query\nquery: {}\n"})
    assert not result.ok
    assert "unexpected top-level key" in result.errors[0]
    assert "zero cubes" in result.errors[0]


def test_an_empty_file_is_not_an_error():
    assert check(base(), {**base(), "cubes/.gitkeep.yml": ""}).ok


def test_an_entity_without_a_name_is_refused():
    result = check(base(), {**base(), "cubes/x.yml": "cubes:\n- sql_table: public.x\n"})
    assert not result.ok
    assert "has no name" in result.errors[0]


def test_two_entities_of_one_name_are_refused():
    files = base()
    files["cubes/copy.yml"] = yaml.safe_dump({"cubes": [deepcopy(ALBUM)]}, sort_keys=False)
    result = check(base(), files)
    assert not result.ok
    assert "defined twice" in result.errors[0]


def test_a_cube_lives_in_its_own_file_in_its_warehouses_folder():
    """The path is the entity: a rebuild replaces a warehouse by folder, and a removal deletes
    one, so a cube anywhere else is one neither would find."""
    files = base()
    files.pop(CUBE)
    files["cubes/moved.yml"] = cube_file(deepcopy(ALBUM))
    result = check(base(), files)
    assert not result.ok
    assert "it belongs at cubes/shop/shop_album.yml" in result.errors[0]


# --- shape --------------------------------------------------------------------


def test_a_view_needs_a_cubes_list():
    files = base()
    files[VIEW] = view_file({"name": "shop_catalog"})
    result = check(base(), files)
    assert not result.ok
    assert "needs a `cubes:` list" in result.errors[0]


def test_a_view_join_path_must_start_at_a_real_cube():
    files = base()
    files[VIEW] = yaml.safe_dump(
        {
            "views": [
                {"name": "shop_catalog", "cubes": [{"join_path": "shop_ghost", "includes": "*"}]}
            ]
        },
        sort_keys=False,
    )
    result = check(base(), files)
    assert not result.ok
    assert "not a cube in this model" in result.errors[0]


# --- tier 2: cubes are append-only --------------------------------------------


def test_removing_a_cube_is_refused():
    files = base()
    files.pop(CUBE)
    result = check(base(), files)
    assert not result.ok
    # The cause leads, not the view it orphaned.
    assert "cube 'shop_album' was removed" in result.errors[0]


def test_renaming_a_cube_is_refused():
    result = check(base(), with_cube({**deepcopy(ALBUM), "name": "shop_albums"}))
    assert not result.ok
    assert "cube 'shop_album' was removed" in result.errors[0]


def test_removing_a_measure_is_refused():
    body = deepcopy(ALBUM)
    body["measures"] = []
    result = check(base(), with_cube(body))
    assert not result.ok
    assert "shop_album.count was removed" in result.errors[0]


def test_renaming_a_member_is_refused():
    body = deepcopy(ALBUM)
    body["dimensions"][1]["name"] = "album_title"
    result = check(base(), with_cube(body))
    assert not result.ok
    assert "shop_album.title was removed" in result.errors[0]


def test_changing_a_members_sql_is_refused():
    body = deepcopy(ALBUM)
    body["dimensions"][1]["sql"] = "upper(title)"
    result = check(base(), with_cube(body))
    assert not result.ok
    assert "`sql` changed" in result.errors[0]


def test_changing_the_table_is_refused():
    result = check(base(), with_cube({**deepcopy(ALBUM), "sql_table": "public.other"}))
    assert not result.ok
    assert "`sql_table` changed" in result.errors[0]


def test_removing_a_join_is_refused():
    body = deepcopy(ALBUM)
    body.pop("joins")
    result = check(base(), with_cube(body))
    assert not result.ok
    assert "the join to 'shop_artist' was removed" in result.errors[0]


def test_documentation_may_be_edited():
    body = deepcopy(ALBUM)
    body["description"] = "One album."
    body["measures"][0]["description"] = "How many albums."
    body["measures"][0]["meta"] = {"ai_context": "count of albums, not tracks"}
    body["dimensions"][1]["title"] = "Album title"
    body["dimensions"][1]["format"] = "id"
    result = check(base(), with_cube(body))
    assert result.ok, result.errors


def test_hiding_a_member_is_refused():
    """`public: false` is not a rename, but it leaves the queryable surface exactly as a
    deletion does."""
    body = deepcopy(ALBUM)
    body["measures"][0]["public"] = False
    result = check(base(), with_cube(body))
    assert not result.ok
    assert "`public` was added" in result.errors[0]


def test_additions_are_allowed():
    body = deepcopy(ALBUM)
    body["measures"].append({"name": "titles", "type": "count_distinct", "sql": "title"})
    body["dimensions"].append({"name": "shouty", "sql": "upper({CUBE}.title)", "type": "string"})
    result = check(base(), with_cube(body))
    assert result.ok, result.errors


def test_a_whole_new_cube_is_allowed():
    files = base()
    files["cubes/shop/shop_artist.yml"] = cube_file(
        {
            "name": "shop_artist",
            "sql_table": "public.artist",
            "data_source": "shop",
            "measures": [{"name": "count", "type": "count"}],
        }
    )
    assert check(base(), files).ok


def test_views_may_be_renamed_removed_and_added():
    files = base()
    files.pop(VIEW)
    files["views/shop/shop_sales.yml"] = view_file(
        {"name": "shop_sales", "cubes": [{"join_path": "shop_album", "includes": "*"}]}
    )
    assert check(base(), files).ok


def test_a_member_the_draft_added_is_not_frozen():
    """The base is the ref as the draft read it: a measure that was never saved is the draft's
    own, so reshaping or dropping it before the save is not a removal."""
    added = deepcopy(ALBUM)
    added["measures"].append({"name": "titles", "type": "count_distinct", "sql": "title"})
    edited = with_cube(added)
    assert check(base(), edited).ok

    reshaped = deepcopy(added)
    reshaped["measures"][1]["type"] = "count"
    assert check(base(), with_cube(reshaped)).ok

    assert check(base(), with_cube(deepcopy(ALBUM))).ok


def test_an_unparseable_deployed_model_warns_rather_than_blocking():
    """Nothing guarantees a saved ref parses — it may have been written outside praxis — so this
    is a real state."""
    broken = {**base(), CUBE: "cubes:\n- name: [\n"}
    result = check(broken, base())
    assert result.ok
    assert "the deployed model does not fully parse" in result.warnings[0]


# --- the ambiguous-sql warning ------------------------------------------------


def test_unqualified_columns():
    assert edits.unqualified_columns("unit_price") == set()
    assert edits.unqualified_columns("{CUBE}.quantity * {CUBE}.unit_price") == set()
    assert edits.unqualified_columns("quantity * unit_price") == {"quantity", "unit_price"}
    # A function name is not a column, and a single column inside an expression still is.
    assert edits.unqualified_columns("SUM(quantity)") == {"quantity"}
    assert edits.unqualified_columns("SUM(a) / SUM(b)") == {"a", "b"}
    assert edits.unqualified_columns("CASE WHEN status IS NULL THEN 0 ELSE 1 END") == {"status"}
    assert edits.unqualified_columns("CONCAT('x', {CUBE}.title)") == set()


def test_a_member_reference_is_not_a_column():
    """`{name}` is Cube's reference to another member, which Cube qualifies itself: a measure
    built from two others has no column in it to qualify."""
    assert edits.unqualified_columns("{total_revenue} / NULLIF({total_units_sold}, 0)") == set()
    assert edits.unqualified_columns("{orders.count} * qty") == {"qty"}
    assert edits.unqualified_columns("{customers}.country || code") == {"code"}


def test_an_added_measure_with_unqualified_sql_warns_but_passes():
    body = deepcopy(ALBUM)
    body["measures"].append({"name": "margin", "type": "sum", "sql": "price - cost"})
    result = check(base(), with_cube(body))
    assert result.ok
    assert "cost, price are unqualified" in result.warnings[0]
    assert "{CUBE}.column" in result.warnings[0]


def test_a_qualified_added_measure_does_not_warn():
    body = deepcopy(ALBUM)
    body["measures"].append({"name": "margin", "type": "sum", "sql": "{CUBE}.price - {CUBE}.cost"})
    result = check(base(), with_cube(body))
    assert result.ok
    assert result.warnings == []


def test_as_message_reads_as_instructions():
    result = check(base(), with_cube({**deepcopy(ALBUM), "sql_table": "public.other"}))
    assert result.as_message().startswith("EDIT REJECTED:")


def test_unqualified_columns_reads_a_quoted_identifier_as_one_column():
    assert edits.unqualified_columns('{CUBE}."Order Total" * 2') == set()
    assert edits.unqualified_columns('"Order Total" * {CUBE}.qty') == {"Order Total"}


# --- where an entity lives, and what it may reach -----------------------------


def test_every_clause_applies_only_to_paths_the_draft_changed():
    """A file the ref already holds — even one a clause would refuse — never blocks an edit to
    another."""
    flat = {**base(), "cubes/flat.yml": cube_file({"name": "flat", "sql_table": "t"})}
    body = deepcopy(ALBUM)
    body["description"] = "One album."
    assert check(flat, with_cube(body, dict(flat))).ok


def test_a_name_must_start_with_a_known_key():
    files = {**base(), "cubes/crm/crm_people.yml": cube_file({"name": "crm_people"})}
    result = check(base(), files)
    assert not result.ok
    assert "the keys are: shop" in result.errors[0]


def test_a_removed_warehouses_files_are_refused_with_what_to_do():
    files = {
        **base(),
        "cubes/old/old_orders.yml": cube_file({"name": "old_orders", "data_source": "old"}),
    }
    result = check(base(), files, removed={"old"})
    assert not result.ok
    assert "warehouse 'old' was removed; delete these files" in result.errors[0]


def test_a_cube_names_its_own_warehouse_as_its_data_source():
    files = {
        **base(),
        "cubes/shop/shop_artist.yml": cube_file({"name": "shop_artist", "data_source": "crm"}),
    }
    result = check(base(), files)
    assert not result.ok
    assert "needs `data_source: shop`" in result.errors[0]


def test_data_source_and_sql_alias_are_frozen_on_a_saved_cube():
    for key, value in (("data_source", "crm"), ("sql_alias", "c_00000000")):
        body = {**deepcopy(ALBUM), key: value}
        result = check(base(), with_cube(body))
        assert not result.ok, key
        assert any(f"`{key}`" in error for error in result.errors), key


def test_a_join_across_warehouses_is_refused():
    body = deepcopy(ALBUM)
    body["joins"].append(
        {"name": "crm_people", "sql": "{CUBE}.a = {crm_people}.a", "relationship": "many_to_one"}
    )
    result = check(base(), with_cube(body), removed=set())
    assert not result.ok
    assert any("joins 'crm_people', in another warehouse" in e for e in result.errors)


def test_a_view_draws_from_its_own_warehouse_only():
    files = {
        **base(),
        "views/shop/shop_mixed.yml": view_file(
            {
                "name": "shop_mixed",
                "cubes": [
                    {"join_path": "shop_album", "includes": "*"},
                    {"join_path": "crm_people", "includes": "*"},
                ],
            }
        ),
    }
    result = check(base(), files)
    assert not result.ok
    assert any("draws on warehouse crm" in error for error in result.errors)


def test_two_entities_in_one_changed_file_are_refused():
    two = {"cubes": [deepcopy(ALBUM), {**deepcopy(ALBUM), "name": "shop_other", "joins": []}]}
    result = check(base(), {**base(), CUBE: yaml.safe_dump(two, sort_keys=False)})
    assert not result.ok
    assert any("one per file" in error or "belongs at" in error for error in result.errors)


def test_a_member_whose_alias_would_be_truncated_is_refused():
    body = deepcopy(ALBUM)
    body["measures"].append({"name": "m" * 60, "type": "count"})
    result = check(base(), with_cube(body))
    assert not result.ok
    assert any("too long" in error for error in result.errors)
    body["sql_alias"] = "c_12345678"
    # A short alias would fit 60 chars of member less the granularity, but `sql_alias` is frozen.
    assert not check(base(), with_cube(body)).ok
