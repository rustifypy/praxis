"""What changed in a warehouse since its model was written, and adding what is new."""

from copy import deepcopy

import yaml

from praxis.modelstore import definitions
from praxis.modelstore.modelgen import build, drift, publish
from praxis.modelstore.modelgen.warehouse import Column, ForeignKey, Schema, Table

KEY = "shop"


def warehouse() -> Schema:
    return Schema(
        tables=[
            Table(
                "stores",
                columns=[Column("id", "integer"), Column("city", "text")],
                primary_key=["id"],
            ),
            Table(
                "sales",
                columns=[
                    Column("id", "integer"),
                    Column("store_id", "integer"),
                    Column("amount", "numeric"),
                    Column("region", "text"),
                ],
                primary_key=["id"],
                foreign_keys=[ForeignKey(["store_id"], "stores", ["id"])],
            ),
        ]
    )


def model(schema: Schema) -> dict[str, str]:
    naming = build.Naming(KEY, "postgres", "public")
    return publish.build_files(build.emit_cubes(schema, naming).bodies, naming)


def compared(files, schema, saved=None) -> drift.Drift:
    return drift.compare(files, {"public": schema}, key=KEY, driver="postgres", saved=saved)


def test_a_model_built_from_the_warehouse_has_drifted_from_nothing():
    found = compared(model(warehouse()), warehouse())
    assert found.clean, found


def test_a_new_table_and_a_new_column_are_offered_with_the_names_the_build_would_give():
    now = warehouse()
    now.tables.append(Table("returns", columns=[Column("id", "integer")], primary_key=["id"]))
    now.table("stores").columns.append(Column("Opened At", "timestamp"))

    found = compared(model(warehouse()), now)

    assert [(t.table, t.cube) for t in found.new_tables] == [("returns", "shop_returns")]
    [column] = found.new_columns
    assert (column.cube, column.column, column.type) == ("shop_stores", "Opened At", "time")
    assert column.member == definitions.member_name("Opened At", "postgres")


def test_a_dropped_column_names_its_member_the_views_showing_it_and_the_queries_asking_it():
    files = model(warehouse())
    files["views/shop/shop_sales_view.yml"] = yaml.safe_dump(
        {
            "views": [
                {"name": "shop_sales_view", "cubes": [{"join_path": "shop_sales", "includes": "*"}]}
            ]
        }
    )
    files["views/shop/shop_cities.yml"] = yaml.safe_dump(
        {
            "views": [
                {
                    "name": "shop_cities",
                    "cubes": [{"join_path": "shop_sales", "includes": ["amount"]}],
                }
            ]
        }
    )
    saved = [
        {
            "kind": "tile",
            "where": "Weekly",
            "title": "By region",
            "query": {"dimensions": ["shop_sales.region"]},
        },
        {
            "kind": "tile",
            "where": "Weekly",
            "title": "Total",
            "query": {"measures": ["shop_sales.count"]},
        },
    ]
    now = warehouse()
    now.table("sales").columns = [c for c in now.table("sales").columns if c.name != "region"]

    found = compared(files, now, saved)

    [gone] = found.missing_columns
    assert (gone.cube, gone.member, gone.column) == ("shop_sales", "region", "region")
    assert gone.used_by == ["view shop_sales_view", "tile By region (Weekly)"]


def test_a_dropped_foreign_key_breaks_its_join_and_a_dropped_table_breaks_its_cube():
    now = warehouse()
    now.table("sales").columns = [c for c in now.table("sales").columns if c.name != "store_id"]
    found = compared(model(warehouse()), now)
    assert [(g.cube, g.column, g.used_by) for g in found.missing_columns] == [
        ("shop_sales", "store_id", ["join to shop_stores"])
    ]

    gone_table = Schema(tables=[t for t in warehouse().tables if t.name != "stores"])
    found = compared(model(warehouse()), gone_table)
    [table] = found.missing_tables
    assert table.cube == "shop_stores" and table.used_by == ["cube shop_sales"]


def test_a_retyped_column_is_reported_and_a_cube_reading_a_query_is_not_guessed_at():
    files = model(warehouse())
    files["cubes/shop/shop_custom.yml"] = yaml.safe_dump(
        {
            "cubes": [
                {
                    "name": "shop_custom",
                    "sql": "SELECT 1 AS x",
                    "measures": [{"name": "count", "type": "count"}],
                }
            ]
        }
    )
    now = warehouse()
    now.table("sales").column("region").data_type = "integer"

    found = compared(files, now)

    assert [(r.member, r.was, r.now) for r in found.retyped] == [("region", "string", "number")]
    assert found.unread == ["shop_custom"]


def test_a_new_table_in_a_schema_the_model_never_read_is_not_drift():
    other = Schema(tables=[Table("audit", columns=[Column("id", "integer")])])
    found = drift.compare(
        model(warehouse()), {"public": warehouse(), "ops": other}, key=KEY, driver="postgres"
    )
    assert found.clean


def test_adding_appends_to_the_cube_keeps_its_comments_and_emits_a_new_cube_that_joins():
    files = model(warehouse())
    path = "cubes/shop/shop_stores.yml"
    files[path] = "# kept by hand\n" + files[path]
    now = warehouse()
    now.table("stores").columns.append(Column("opened_at", "timestamp"))
    now.tables.append(
        Table(
            "returns",
            columns=[Column("id", "integer"), Column("store_id", "integer")],
            primary_key=["id"],
            foreign_keys=[ForeignKey(["store_id"], "stores", ["id"])],
        )
    )

    added = drift.additions(
        files,
        {"public": now},
        key=KEY,
        driver="postgres",
        tables=["public.returns"],
        columns=["shop_stores.opened_at"],
    )

    assert added.cubes == ["shop_returns"] and added.columns == ["shop_stores.opened_at"]
    assert added.files[path].startswith("# kept by hand")
    stores = yaml.safe_load(added.files[path])["cubes"][0]
    assert stores["dimensions"][-1] == {
        "name": "opened_at",
        "sql": '{CUBE}."opened_at"',
        "type": "time",
    }
    returns = yaml.safe_load(added.files["cubes/shop/shop_returns.yml"])["cubes"][0]
    assert [join["name"] for join in returns["joins"]] == ["shop_stores"]
    after = {**files, **added.files}
    assert compared(after, now).clean


def test_adding_what_is_no_longer_new_adds_nothing_and_says_so():
    files = model(warehouse())
    added = drift.additions(
        files,
        {"public": deepcopy(warehouse())},
        key=KEY,
        driver="postgres",
        tables=["public.gone"],
        columns=["shop_stores.city"],
    )
    assert added.files == {} and len(added.notes) == 2
