"""What a warehouse's tables and columns are called in the model, and where each lands.

Every rule here guards against one thing Cube or a database does silently: Postgres truncates an
alias past 63 characters (so two members become one column), a case-insensitive disk folds two
files into one, and Cube compiles every `*.yml` it can find.
"""

from praxis.modelstore import definitions as d
from praxis.modelstore.client import explain


def test_a_table_in_the_default_schema_is_the_key_and_the_table():
    assert d.entity_name("retail", "public", "orders", "postgres") == "retail_orders"
    assert d.entity_name("shop", "dbo", "orders", "mssql") == "shop_orders"


def test_a_table_elsewhere_carries_its_schema():
    assert d.entity_name("retail", "sales", "orders", "postgres") == "retail_sales_orders"


def test_a_name_that_had_to_change_carries_a_hash_of_the_original():
    """So `Orders` and `orders` are never one cube, nor one file on a case-insensitive disk."""
    upper = d.entity_name("retail", "public", "Orders", "postgres")
    lower = d.entity_name("retail", "public", "orders", "postgres")
    assert lower == "retail_orders"
    assert upper.startswith("retail_orders_") and upper != lower
    assert d.sanitise("Order Items") != d.sanitise("order_items")
    assert d.sanitise("2024_sales").startswith("x_2024_sales")


def test_the_key_is_recovered_from_any_name():
    assert d.warehouse_of("retail_fact_daily_sales") == "retail"
    assert d.path_of("cube", "retail_orders") == "cubes/retail/retail_orders.yml"
    assert d.path_of("view", "crm_people") == "views/crm/crm_people.yml"


def test_an_sql_alias_is_short_fixed_and_says_which_kind():
    cube = d.sql_alias_of("retail_a_very_long_table_name_indeed", "cube")
    view = d.sql_alias_of("retail_a_very_long_table_name_indeed", "view")
    assert len(cube) == len(view) == 10
    assert cube.startswith("c_") and view.startswith("v_")
    assert d.sql_alias_of("retail_orders", "cube") == d.sql_alias_of("retail_orders", "cube")


def test_a_member_alias_counts_its_granularity_and_camel_case():
    """`c_xxxxxxxx__<member>_quarter` must fit, and Cube snake-cases `orderTotal` on the way."""
    fits = "m" * (63 - 10 - 2 - len("_quarter"))
    assert d.alias_fits("c_00000000", fits, "postgres")
    assert not d.alias_fits("c_00000000", fits + "m", "postgres")
    camel = "m" * (len(fits) - 1) + "M"
    assert not d.alias_fits("c_00000000", camel, "postgres")
    assert d.alias_fits("c_00000000", fits + "m", "bigquery"), "bigquery allows 300"


def test_a_member_keeps_its_column_name_when_it_can():
    assert d.member_name("unit_price") == "unit_price"
    assert d.member_name("OrderTotal") == "OrderTotal"
    long = d.member_name("x" * 60)
    assert long != "x" * 60 and d.alias_fits("c_00000000", long)
    assert d.member_name("order total").startswith("order_total_")


def test_identifiers_are_quoted_the_way_the_database_quotes():
    assert d.quote("postgres", "Order Items") == '"Order Items"'
    assert d.quote("postgres", 'say "hi"') == '"say ""hi"""'
    assert d.quote("mysql", "order") == "`order`"
    assert d.quote("bigquery", "a`b") == "`a``b`"


def test_folders_say_which_warehouses_a_ref_holds_and_what_is_stray():
    paths = [
        "cubes/retail/retail_orders.yml",
        "views/retail/retail_sales.yml",
        "cubes/crm/crm_people.yml",
        "cubes/orders.yml",
        "views/old/deep/x.yml",
    ]
    assert d.warehouses_in(paths) == {"retail", "crm"}
    # `crm` has no row any more, so its folder is stray too.
    assert d.stray(paths, {"retail"}) == [
        "cubes/crm/crm_people.yml",
        "cubes/orders.yml",
        "views/old/deep/x.yml",
    ]


def test_cubes_refusals_name_the_warehouse_and_what_to_do():
    undeclared = explain(400, "Error: The retail data source is missing in the config")
    assert "warehouse 'retail' is not in the running deployment yet" in undeclared
    assert "docker compose up -d" in undeclared
    refused = explain(400, "Unable to connect to the database (postgres#retail): bad password")
    assert refused.startswith("warehouse 'retail' refused the connection")
