"""The compose file handed over to run a deployment with.

It is the whole interface between this portal and whoever runs the services, and it is
*generated* — so what matters is that it is complete (a missing secret is a deployment that
starts and then refuses every query), self-contained (no `build:`, no `env_file`, nothing
relative to a directory the user does not have), and that no variable survives unresolved.

The templates are inlined in `deployenv` rather than read off disk, so a wheel can render one.
The semantic layer is published images built elsewhere; only the sandbox is still built here.
"""

import json
import platform
import re

import pytest
import yaml

from praxis.core import deployenv, warehouses
from praxis.core.deployment import Deployment
from praxis.core.warehouses import Warehouse

SHOP = Deployment(
    api_secret="secret-" + "s" * 33,
    store_token="write-tok",
    sandbox_token="sandbox-tok",
)

RETAIL = Warehouse(
    key="retail",
    driver="postgres",
    settings={
        "CUBEJS_DB_HOST": "warehouse.internal",
        "CUBEJS_DB_NAME": "shop",
        "CUBEJS_DB_USER": "praxis",
    },
    secrets=["CUBEJS_DB_PASS"],
)

# How the hand-over names a secret: a variable the `.env` beside it must supply.
FROM_ENV = re.compile(r"\$\{(CUBEJS_DS_[A-Z0-9_]+):\?add \1 to the \.env beside this file\}")


def semantic(*rows: Warehouse, deployment: Deployment = SHOP) -> str:
    return deployenv.semantic(deployment, list(rows) or [RETAIL])


def one(driver: str, **values: str) -> Warehouse:
    """A warehouse as the add route stores it: secret values dropped, their names kept."""
    settings, secrets = warehouses.split(values)
    return Warehouse(key="wh", driver=driver, settings=settings, secrets=sorted(secrets))


def cube_env(text: str) -> dict:
    return yaml.safe_load(text)["services"]["cube-api"]["environment"]


def settings_in(text: str) -> dict[str, str]:
    """Every service's `environment:` entries as one map — enough for "is it present", which is
    what a missing secret looks like. Keyed on SHOUTY names so compose's own structural keys
    (`image`, `init`, `cpus`) stay out of it.

    Credential values arrive quoted, so this reads them the way YAML would: a certificate is
    several lines and a key file is JSON, and neither is a bare scalar."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "-")) and ": " in line:
            key, _, value = line.partition(": ")
            if re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                value = value.strip()
                out[key] = json.loads(value) if value.startswith('"') else value
    return out


def test_no_variable_survives_the_render():
    """The whole point of the guard: a file with `${...}` left in it reads as complete and dies
    at `up` with compose's message about an environment nobody was told to set.

    A literal `$` may appear, but only doubled — compose interpolates the whole file after
    parsing it, config content included, so a single one is a variable nobody set. The one
    variable left is a secret's, read from the `.env`, and each says so when it is missing."""
    for text in (semantic(), deployenv.sandbox(SHOP)):
        rest = FROM_ENV.sub("", text)
        assert "${" not in rest
        assert "$" not in rest.replace("$$", "")
    assert FROM_ENV.findall(semantic()) == ["CUBEJS_DS_RETAIL_DB_PASS"]


def test_the_file_is_self_contained():
    """It is run in whatever directory it was downloaded to, so anything relative to the source
    tree — a build context, a mounted config, an env_file — is a file the user does not have."""
    text = semantic()
    assert "build:" not in text
    assert "env_file" not in text
    assert "./" not in text, "a relative path cannot resolve where this file is run"


def test_every_secret_the_semantic_layer_needs_is_there():
    """Cube signs with the first and the store checks the other two — one missing is a
    deployment that runs and then refuses everything."""
    env = settings_in(semantic())
    assert env["CUBEJS_API_SECRET"] == SHOP.api_secret
    assert env["MODELSTORE_SERVICE_TOKEN"] == "write-tok"


def test_each_warehouse_is_passed_through_whole_under_its_key():
    """Every variable carries the key, which is Cube's own rule for a data source's settings.
    The password is there by name only: its value is in the `.env`, never in this file."""
    env = settings_in(semantic())
    assert env["CUBEJS_DS_RETAIL_DB_TYPE"] == "postgres"
    assert env["CUBEJS_DS_RETAIL_DB_NAME"] == "shop"
    assert FROM_ENV.fullmatch(env["CUBEJS_DS_RETAIL_DB_PASS"])
    assert "CUBEJS_DB_PASS" not in env, "an undecorated password reaches no data source"


def test_no_secret_value_is_ever_in_the_file():
    """What was typed into a secret field is split off before anything is stored, so the
    hand-over cannot hold it: it names the variable, and `env_names` lists what to supply."""
    found = one("snowflake", CUBEJS_DB_USER="me", CUBEJS_DB_PASS="hunter2", CUBEJS_DB_NAME="d")
    assert found.secrets == ["CUBEJS_DB_PASS"]
    assert "hunter2" not in semantic(found)
    assert deployenv.env_names([found]) == [
        {"name": "CUBEJS_DS_WH_DB_PASS", "key": "wh", "setting": "CUBEJS_DB_PASS"}
    ]


@pytest.mark.parametrize(
    "name",
    [
        "CUBEJS_DB_PASS",
        "CUBEJS_AWS_SECRET",
        "CUBEJS_DB_DATABRICKS_TOKEN",
        "CUBEJS_DB_DUCKDB_MOTHERDUCK_TOKEN",
        "CUBEJS_DB_BQ_CREDENTIALS",
        "CUBEJS_DB_SNOWFLAKE_PRIVATE_KEY",
    ],
)
def test_every_secret_field_in_the_form_is_kept_out_of_the_store(name):
    settings, secrets = warehouses.split({name: "x", "CUBEJS_DB_HOST": "h"})
    assert secrets == {name: "x"} and settings == {"CUBEJS_DB_HOST": "h"}


def test_an_env_line_reaches_the_deployment_as_typed():
    """Compose reads `.env` too: single quotes are literal, `$` and `#` included. A value
    holding a single quote is double-quoted, where `\\`, `\\"` and `$$` are its escapes."""
    assert (
        deployenv.env_line("wh", "CUBEJS_DB_PASS", 'p$ss#w"d') == "CUBEJS_DS_WH_DB_PASS='p$ss#w\"d'"
    )
    assert (
        deployenv.env_line("wh", "CUBEJS_DB_PASS", "it's $1 \\")
        == 'CUBEJS_DS_WH_DB_PASS="it\'s $$1 \\\\"'
    )


def test_default_is_declared_by_type_alone():
    """Cube refuses to boot without an undecorated type (F3), and no cube names `default`, so a
    type and nothing else: no host, so nothing is ever connected to."""
    env = settings_in(semantic())
    assert env["CUBEJS_DATASOURCES"] == "default,retail"
    assert env["CUBEJS_DB_TYPE"] == "postgres"
    assert not [name for name in env if name.startswith("CUBEJS_DB_") and name != "CUBEJS_DB_TYPE"]


def test_with_no_warehouse_the_file_still_renders():
    env = settings_in(deployenv.semantic(SHOP, []))
    assert env["CUBEJS_DATASOURCES"] == "default"


def test_two_warehouses_are_two_data_sources():
    crm = Warehouse(key="crm", driver="mysql", settings={"CUBEJS_DB_HOST": "crm.internal"})
    env = settings_in(semantic(RETAIL, crm))
    assert env["CUBEJS_DATASOURCES"] == "default,retail,crm"
    assert env["CUBEJS_DS_CRM_DB_TYPE"] == "mysql"
    assert env["CUBEJS_DS_CRM_DB_HOST"] == "crm.internal"
    assert env["CUBEJS_DS_RETAIL_DB_HOST"] == "warehouse.internal"


def test_decorate_is_cubes_rule_for_any_variable():
    assert deployenv.decorate("retail", "CUBEJS_DB_HOST") == "CUBEJS_DS_RETAIL_DB_HOST"
    assert deployenv.decorate("lake", "CUBEJS_AWS_KEY") == "CUBEJS_DS_LAKE_AWS_KEY"


def test_whatever_keys_were_configured_are_what_the_file_carries():
    """The marker exists because the key names are the connection's, not this file's: postgres
    has host/user/pass where Databricks has a URL and a token, and a warehouse nothing here has
    heard of has its own. A fixed list in the template could only ever serve one of them."""
    databricks = one(
        "databricks-jdbc",
        CUBEJS_DB_DATABRICKS_URL="jdbc://host",
        CUBEJS_DB_DATABRICKS_TOKEN="dapi-tok",
    )
    env = settings_in(semantic(databricks))
    assert env["CUBEJS_DS_WH_DB_DATABRICKS_URL"] == "jdbc://host"
    assert "CUBEJS_DS_WH_DB_HOST" not in env, "postgres's keys leaked into a driver without them"


def test_only_a_jdbc_warehouse_moves_cube_to_the_jdk_image():
    plain = yaml.safe_load(semantic())["services"]["cube-api"]
    assert plain["image"] == deployenv.CUBE_IMAGE
    assert "platform" not in plain
    jdk = yaml.safe_load(semantic(RETAIL, one("databricks-jdbc")))["services"]["cube-api"]
    assert jdk["image"] == deployenv.CUBE_JDK_IMAGE
    assert jdk["platform"] == "linux/amd64"


def test_the_sandbox_is_its_own_file_and_the_two_share_nothing():
    """Two deployments, so two files. One holding both would say they must run together, and
    the whole point is that the sandbox can live anywhere, or nowhere."""
    sandbox = settings_in(deployenv.sandbox(SHOP))
    assert sandbox["SANDBOX_TOKEN"] == "sandbox-tok"

    layer = settings_in(semantic())
    assert "SANDBOX_TOKEN" not in layer
    assert not set(sandbox) & set(layer), "a secret or a port is in both files"


def test_no_image_tracks_a_moving_tag():
    """The store reports no contract, so which build a hand-over names is the only compatibility
    control there is — and `latest` means "whatever was newest on the machine that pulled it",
    which is how a file that worked yesterday starts refusing every query."""
    text = semantic()
    images = [line.split("image:")[1].strip() for line in text.splitlines() if "image:" in line]
    assert len(images) == 3
    for image in images:
        tag = image.split("/")[-1].partition(":")[2]
        assert tag, f"{image} is untagged"
        assert tag != "latest", f"{image} tracks a moving tag"


def test_the_cubestore_image_can_be_pulled_where_the_file_was_generated():
    """Cube Store publishes one architecture per tag and no multi-arch manifest, so the wrong
    one fails at `up` with "no matching manifest for linux/arm64/v8" rather than falling back.
    A hand-over naming `latest` on an Apple Silicon machine cannot start at all, and hand-editing
    a generated file is not something anyone should have to know to do."""
    image = next(
        line.split("image:")[1].strip()
        for line in semantic().splitlines()
        if "image:" in line and "cubestore" in line
    )
    arm = platform.machine() in ("arm64", "aarch64")
    assert image == f"cubejs/cubestore:{deployenv.CUBE_VERSION}{'-arm64v8' if arm else ''}"


def test_production_mode_by_default():
    """Dev mode disables JWT verification entirely, and this file is written to be run on a
    machine that is not this one."""
    assert settings_in(semantic())["CUBEJS_DEV_MODE"] == "false"


def test_only_the_store_publishes_a_port():
    """Cube is reached through the store at /refs/<ref>/query, so publishing it would be a
    second door in — and the only one not behind the store's token.

    The *number* is deliberately not asserted against a portal-side constant: the portal is told
    an address and never reaches a guessed one, so which port is published belongs to the compose
    file. Asserted as "exactly one published port, and it is not Cube's"."""
    published = [
        line.strip() for line in semantic().splitlines() if line.strip().startswith('- "127.0.0.1:')
    ]
    assert len(published) == 1, published
    assert "4000" not in published[0], "Cube's port is published"
    assert ":8000" in published[0], "the store's container port moved without this test noticing"


def test_the_comments_survive():
    """They are the only documentation for a file the user now owns and is expected to edit,
    which is why this renders textually instead of through pyyaml."""
    text = semantic()
    assert "# " in text
    assert "not published" in text, "the explanation of why Cube has no port is gone"


def test_a_missing_required_value_is_refused_rather_than_rendered():
    """A deployment whose driver fields were never filled in cannot produce a file. Better a
    named variable than a compose file that fails at `up`."""
    with pytest.raises(RuntimeError) as caught:
        deployenv.semantic(Deployment(), [RETAIL])
    assert "MODELSTORE_SERVICE_TOKEN" in str(caught.value) or "API_SECRET" in str(caught.value)


def test_a_pasted_certificate_survives_the_file():
    """It is pasted, because the deployment reading it may not be on this machine and a file
    path would name a file it cannot see, and it is several lines, which bare is not a YAML
    value at all. So this asserts through a real YAML parse. A certificate is public, so it is
    a setting; a key file is a secret and goes to the `.env`."""
    certificate = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"
    env = cube_env(semantic(one("postgres", CUBEJS_DB_SSL_CA=certificate)))
    assert env["CUBEJS_DS_WH_DB_SSL_CA"] == certificate, "the certificate lost its line breaks"


def test_a_dollar_sign_in_a_setting_reaches_the_deployment_whole():
    """Compose interpolates its own variables *after* parsing the YAML, so `$` doubles on the
    way out: unescaped, `sa$les` would arrive as `sa` plus a warning about an environment
    nobody was asked to set."""
    written = cube_env(semantic(one("postgres", CUBEJS_DB_NAME="sa$les")))["CUBEJS_DS_WH_DB_NAME"]
    assert written == "sa$$les", "compose will eat the rest of this value"
    assert written.replace("$$", "$") == "sa$les", "what the container ends up with"


def test_what_a_warehouse_cannot_connect_without_is_answered_in_words():
    """The answer becomes a message someone reads while a form is still on screen, so it is the
    words from the form and never the spelling of an environment variable."""
    assert deployenv.missing("postgres", {"CUBEJS_DB_HOST": "db"}) == ["a database", "a user"]
    assert deployenv.missing("postgres", {"CUBEJS_DB_HOST": "  "}) == [
        "a host",
        "a database",
        "a user",
    ], "blank is missing, not present"
    assert deployenv.missing("bigquery", {}) == ["a project", "a service account key"]


def test_a_warehouse_this_has_never_heard_of_is_owed_nothing():
    """The counterpart of the free-form settings in the form: an unlisted warehouse is connected
    by typing its own, and a guessed requirement would refuse exactly that case."""
    assert deployenv.missing("timescale", {}) == []


def test_a_warehouse_the_portal_does_not_know_renders_the_same():
    """The point of dropping the driver field tables: an unlisted type is configured, not
    refused, and its variables reach the file untouched."""
    env = settings_in(
        semantic(
            one(
                "clickhouse",
                CUBEJS_DB_URL="https://ch.internal:8443",
                CUBEJS_DB_CLICKHOUSE_READONLY="true",
            )
        )
    )
    assert env["CUBEJS_DS_WH_DB_TYPE"] == "clickhouse"
    assert env["CUBEJS_DS_WH_DB_CLICKHOUSE_READONLY"] == "true"


def test_cube_keys_its_compiled_model_on_the_snapshot_ctime_too():
    """A ref recreated after its rev file was swept starts again at 1, so `ref@rev` alone would
    serve it the old model out of Cube's cache. The snapshot's ctime tells the two apart."""
    from praxis.core.deployenv import CUBE_CONFIG

    assert 'return f"{ref}@{snap.name}@{snap.stat().st_ctime_ns}"' in CUBE_CONFIG
