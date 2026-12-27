"""The HTTP surface: auth, the chat and result routes, sources and dashboards.

What is asserted is what only exists at this layer, since the pure functions underneath are
covered on their own: the token middleware, the status codes, the route shapes, and the
derived fields the browser is forbidden from recomputing.

No containers and no model calls, per the repo's rule. `app.state` is populated directly
rather than by running the lifespan, because the real one opens `~/.praxis` — the databases
here are all under tmp_path. Nothing needs a container stubbed: the portal does not run the
deployment, so "is it up" is an HTTP probe and respx answers it.
"""

import httpx
import pytest
from fastapi import HTTPException

from praxis.api import server

STORE_URL = "http://store:8000"
"""An address, for the routes that read the model rather than query it."""


# --- the token middleware ----------------------------------------------------


async def test_healthz_needs_no_token():
    """The one route the middleware lets past, so a launcher can poll for readiness."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test"
    ) as bare:
        assert (await bare.get("/api/healthz")).status_code == 200


async def test_every_other_route_is_refused_without_the_token():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test"
    ) as bare:
        for path in (
            "/api/chats",
            "/api/ide/model/summary",
            "/api/onboarding/deployment",
            "/api/dashboard",
            "/",
        ):
            assert (await bare.get(path)).status_code == 401, path


async def test_a_wrong_token_is_refused():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test"
    ) as bare:
        assert (await bare.get("/api/chats?token=not-the-token")).status_code == 401


async def test_a_token_in_the_query_string_is_moved_into_a_cookie(api):
    """So a reload and an EventSource carry it implicitly — neither can set a header."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://test"
    ) as bare:
        response = await bare.get(f"/api/chats?token={server.TOKEN}")
    assert response.status_code == 200
    assert response.cookies[server.COOKIE] == server.TOKEN


# --- chats -------------------------------------------------------------------


async def test_a_chat_is_created_listed_renamed_and_deleted(api):
    assert (await api.get("/api/chats")).json() == []

    created = (await api.post("/api/chats", json={"title": "Revenue"})).json()
    chat_id = created["id"]
    assert [c["title"] for c in (await api.get("/api/chats")).json()] == ["Revenue"]

    await api.patch(f"/api/chats/{chat_id}", json={"title": "Revenue by month"})
    assert (await api.get("/api/chats")).json()[0]["title"] == "Revenue by month"

    assert (await api.delete(f"/api/chats/{chat_id}")).status_code == 200
    assert (await api.get("/api/chats")).json() == []


async def test_a_replayed_transcript_is_the_event_log(api):
    """`events` is the whole contract with the browser, so the route returns it verbatim."""
    chat = (await api.post("/api/chats", json={})).json()
    assert (await api.get(f"/api/chats/{chat['id']}/events")).json() == []


async def test_stopping_a_chat_with_nothing_in_flight_is_not_an_error(api):
    chat = (await api.post("/api/chats", json={})).json()
    assert (await api.post(f"/api/chats/{chat['id']}/stop")).status_code == 200


async def test_approving_when_nothing_is_waiting_is_a_404_rather_than_a_silent_ok(api):
    """A click that lands after the turn ended must not read as having approved anything."""
    chat = (await api.post("/api/chats", json={})).json()
    response = await api.post(f"/api/chats/{chat['id']}/approve", json={"decision": "yes"})
    assert response.status_code == 404


async def test_a_decision_reaches_the_waiting_script(api):
    import asyncio

    chat = (await api.post("/api/chats", json={})).json()
    queue = asyncio.Queue()
    server.app.state.approvals[chat["id"]] = queue

    assert (
        await api.post(f"/api/chats/{chat['id']}/approve", json={"decision": "always"})
    ).status_code == 200
    assert queue.get_nowait() == "always"
    # And the chat is not asked again, which is what "always" means past this turn.
    assert chat["id"] in server.app.state.always


async def test_an_invented_decision_is_refused_by_the_schema(api):
    """Before the handler, so a typo cannot land as a "yes" by falling through a comparison."""
    chat = (await api.post("/api/chats", json={})).json()
    response = await api.post(f"/api/chats/{chat['id']}/approve", json={"decision": "maybe"})
    assert response.status_code == 422


class FakeSandbox:
    """The sandbox service, as the routes see it. Its own suite covers what a real one does; what
    matters here is that these routes proxy rather than touch a filesystem."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.uploaded: list[tuple[str, bytes]] = []
        self.deleted: list[str] = []
        self.forgotten: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def upload(self, chat_id, filename, data):
        """The path and the profile in one answer, as the real client returns them."""
        self.uploaded.append((filename, data))
        stored = f"uploads/{filename}"
        self.files[stored] = data
        return {
            "path": stored,
            "profile": {
                "path": stored,
                "rows": 2,
                "columns": [
                    {"name": "a", "type": "BIGINT"},
                    {"name": "b", "type": "BIGINT"},
                ],
            },
        }

    async def _send(self, method, path, **kwargs):
        if path.startswith("/files/") and method == "DELETE":
            self.deleted.append(path.split("/", 3)[3])
            return {}
        if path.startswith("/workspace/"):
            self.forgotten.append(path.rsplit("/", 1)[1])
            return {}
        return {}

    async def read(self, chat_id, path):
        from praxis.sandbox import SandboxError

        if path not in self.files:
            raise SandboxError(f"no file at {path!r}", status=404)
        return self.files[path], path.rsplit("/", 1)[-1]

    async def delete(self, chat_id, path):
        await self._send("DELETE", f"/files/{chat_id}/{path}")

    async def forget(self, chat_id):
        await self._send("DELETE", f"/workspace/{chat_id}")

    async def listing(self, chat_id):
        return sorted(self.files), sorted(p for p in self.files if p.startswith("uploads/"))


@pytest.fixture
def fake_sandbox(monkeypatch):
    from praxis.api.chat import controller as workspace_controller
    from praxis.api.chat_management import controller as chat_controller

    fake = FakeSandbox()

    async def opened(*args, **kwargs):
        return fake

    monkeypatch.setattr(workspace_controller, "open_sandbox", opened)
    monkeypatch.setattr(chat_controller, "open_sandbox", opened)
    return fake


@pytest.fixture
def no_sandbox(monkeypatch):
    """A deployment with none configured — which is every deployment until one is run."""
    from praxis.api.chat import controller as workspace_controller
    from praxis.api.chat_management import controller as chat_controller
    from praxis.sandbox import SandboxError

    async def refused(*args, **kwargs):
        raise SandboxError("no sandbox is configured for this deployment")

    monkeypatch.setattr(workspace_controller, "open_sandbox", refused)
    monkeypatch.setattr(chat_controller, "open_sandbox", refused)


async def test_deleting_a_chat_asks_the_sandbox_to_drop_its_workspace(api, fake_sandbox):
    """The workspace is the sandbox's, so this is a request rather than an `rmtree` — and a
    best-effort one, since a transcript that is gone must not leave the chat undeletable."""
    chat = (await api.post("/api/chats", json={})).json()
    assert (await api.delete(f"/api/chats/{chat['id']}")).status_code == 200
    assert fake_sandbox.forgotten == [chat["id"]]


async def test_a_chat_still_deletes_with_the_sandbox_down(api, no_sandbox):
    chat = (await api.post("/api/chats", json={})).json()
    assert (await api.delete(f"/api/chats/{chat['id']}")).status_code == 200
    assert (await api.get("/api/chats")).json() == []


# --- files in and out of a workspace -----------------------------------------
# The workspace lives in the sandbox service, so these routes are a proxy: what is asserted here
# is the proxying and the statuses, and the path guard is covered by the service's own suite.


async def upload(api, chat_id: str, name: str, body: bytes = b"a,b\n1,2\n"):
    return await api.post(f"/api/chats/{chat_id}/files", files={"file": (name, body, "text/csv")})


async def test_an_upload_is_handed_over_and_its_shape_reported_back(api, fake_sandbox):
    """Profiled by the service on arrival, so this is one round trip and the columns are known
    before the first question about the file."""
    chat = (await api.post("/api/chats", json={})).json()
    body = (await upload(api, chat["id"], "orders.csv")).json()

    assert body["path"] == "uploads/orders.csv"
    assert body["rows"] == 2 and body["columns"] == 2
    assert fake_sandbox.uploaded == [("orders.csv", b"a,b\n1,2\n")]


async def test_a_file_over_the_cap_is_refused_before_it_is_handed_over(api, fake_sandbox):
    """Content-Length is the cheap refusal and the running total is the real one — a chunked
    upload sends no length at all."""
    from praxis.api.chat import controller as workspace_controller

    chat = (await api.post("/api/chats", json={})).json()
    over = b"x" * (workspace_controller.MAX_BYTES + 1)
    response = await upload(api, chat["id"], "big.csv", over)
    assert response.status_code == 413
    assert "100 MB" in response.text
    assert fake_sandbox.uploaded == []


async def test_uploading_to_an_unknown_chat_is_a_404(api, fake_sandbox):
    assert (await upload(api, "ghost", "orders.csv")).status_code == 404


async def test_no_sandbox_is_a_503_rather_than_a_500(api, no_sandbox):
    """A deployment without one is a working deployment that cannot run Python, so the status
    has to say "not here" rather than "broken"."""
    chat = (await api.post("/api/chats", json={})).json()
    assert (await upload(api, chat["id"], "orders.csv")).status_code == 503


async def test_a_written_file_comes_back_out(api, fake_sandbox):
    fake_sandbox.files["chart.png"] = b"\x89PNG\r\n"
    chat = (await api.post("/api/chats", json={})).json()

    response = await api.get(f"/api/chats/{chat['id']}/files/chart.png")
    assert response.status_code == 200
    assert response.content == b"\x89PNG\r\n"
    # Inline, so an image renders in the transcript rather than downloading.
    assert "attachment" not in response.headers.get("content-disposition", "")


async def test_a_csv_is_a_download_and_a_missing_file_is_the_services_answer(api, fake_sandbox):
    fake_sandbox.files["summary.csv"] = b"a,b\n1,2\n"
    chat = (await api.post("/api/chats", json={})).json()

    served = await api.get(f"/api/chats/{chat['id']}/files/summary.csv")
    assert "attachment" in served.headers["content-disposition"]
    assert (await api.get(f"/api/chats/{chat['id']}/files/nope.csv")).status_code == 404


async def test_taking_a_file_back_reaches_the_sandbox(api, fake_sandbox):
    """The composer's ✕ deletes the file rather than only the chip: the prompt is built from
    `uploads/` every turn, so a chip removed while the file stayed would keep describing it."""
    fake_sandbox.files["uploads/orders.csv"] = b"a,b\n"
    chat = (await api.post("/api/chats", json={})).json()
    assert (
        await api.delete(f"/api/chats/{chat['id']}/files/uploads/orders.csv")
    ).status_code == 200
    assert fake_sandbox.deleted == ["uploads/orders.csv"]


# --- dashboards --------------------------------------------------------------


async def test_an_unknown_dashboard_reads_as_404_but_refreshes_as_a_failed_run(api):
    """Not an inconsistency to fix here: `refresh._open` returns an outcome rather than raising,
    so that a check cannot apply to `validate` and not to `refresh`. The button renders the
    outcome, so a deleted board reports `failed` instead of throwing."""
    assert (await api.get("/api/dashboard/nope")).status_code == 404
    response = await api.post("/api/dashboard/nope/refresh")
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert "nope" in response.json()["error"]


async def test_refreshing_an_empty_board_is_refused_not_ok(api):
    """`validate` calls an empty board ok and `refresh` calls it refused, deliberately — there
    is nothing to run. The status is what the button reports."""
    _, boards, _ = api.stores
    board = await boards.create("Weekly")
    body = (await api.post(f"/api/dashboard/{board.id}/refresh")).json()
    assert body["ok"] is False
    assert body["status"] == "refused"
    assert body["tiles"] == []


async def test_a_dashboard_is_listed_renamed_and_deleted(api):
    _, boards, _ = api.stores
    board = await boards.create("Weekly")

    listed = (await api.get("/api/dashboard")).json()
    assert [b["title"] for b in listed] == ["Weekly"]

    await api.patch(f"/api/dashboard/{board.id}", json={"title": "Monthly"})
    assert (await api.get(f"/api/dashboard/{board.id}")).json()["title"] == "Monthly"

    assert (await api.delete(f"/api/dashboard/{board.id}")).status_code == 200
    assert (await api.get("/api/dashboard")).json() == []


async def test_a_listed_dashboard_names_its_tiles(api):
    _, boards, _ = api.stores
    board = await boards.create("Weekly")
    await boards.add_tile(board.id, "Revenue by region", {"measures": ["sales.revenue"]}, {})

    [listed] = (await api.get("/api/dashboard")).json()
    assert listed["tiles"] == 1
    assert listed["tile_titles"] == ["Revenue by region"]


# --- connecting --------------------------------------------------------------

CHINOOK = {
    "key": "chinook",
    "label": "Chinook",
    "driver": "postgres",
    "description": "Music store",
    "values": {
        "CUBEJS_DB_HOST": "host.docker.internal",
        "CUBEJS_DB_PORT": "5433",
        "CUBEJS_DB_NAME": "chinook",
        "CUBEJS_DB_USER": "praxis",
        "CUBEJS_DB_PASS": "s3cret",
    },
}

WAREHOUSES = "/api/onboarding/warehouses"


@pytest.fixture
def answering(monkeypatch):
    """Both services reachable, so a test can get past step two of connecting. The addresses in
    these tests answer nothing, and `PUT /deployment` stores only what passed."""
    from praxis.api.onboarding import reachable, routes

    async def reached(deployment, service, url):
        return reachable.Reached(True, "ok")

    monkeypatch.setattr(routes.reachable, "test", reached)


async def test_there_is_no_deployment_before_the_first_warehouse(api):
    assert (await api.get("/api/onboarding/deployment")).json() is None


async def test_the_first_warehouse_mints_every_secret_the_deployments_need(api):
    """All three, with the first warehouse and never again — they go into files someone runs
    elsewhere.

    Asserted through the route rather than on `render`, because the renderer's own tests hand
    it a populated `Deployment`: `sandbox_token` was a column nothing minted, and every one of
    them passed while the sandbox's file went out with `SANDBOX_TOKEN=`.
    """
    assert (await api.post(WAREHOUSES, json=CHINOOK)).status_code == 200

    _, _, sources = api.stores
    deployment = await sources.current()
    minted = {
        "api_secret": deployment.api_secret,
        "store_token": deployment.store_token,
        "sandbox_token": deployment.sandbox_token,
    }
    blank = [name for name, value in minted.items() if not value]
    assert not blank, f"minted nothing for {blank}"
    assert len(set(minted.values())) == 3, "a secret is reused across roles"


async def test_warehouses_are_added_up_to_the_cap_and_a_key_once(api, monkeypatch):
    from praxis.core import warehouses

    monkeypatch.setattr(warehouses, "MAX_WAREHOUSES", 2)
    await api.post(WAREHOUSES, json=CHINOOK)
    again = await api.post(WAREHOUSES, json=CHINOOK)
    assert again.status_code == 409 and "already" in again.json()["detail"]
    second = (await api.post(WAREHOUSES, json={**CHINOOK, "key": "crm"})).json()
    assert [w["key"] for w in second["warehouses"]] == ["chinook", "crm"]
    assert set(second["pending_apply"]) == {"chinook", "crm"}
    third = await api.post(WAREHOUSES, json={**CHINOOK, "key": "shop"})
    assert third.status_code == 409 and "at most 2" in third.json()["detail"]


@pytest.fixture
def two_refs(monkeypatch, model_store, opening):
    """`chinook`'s folders on main and on `sales`, for the removal routes."""
    from praxis.api.onboarding import removal

    held = model_store(
        main={"cubes/chinook/chinook_album.yml": "cubes: []\n"},
        sales={"cubes/chinook/chinook_album.yml": "cubes: []\n"},
    )
    monkeypatch.setattr(removal, "open_store", opening(held))
    return held


async def test_removing_answers_what_it_affects_and_waits_for_that_id(api, two_refs):
    await api.post(WAREHOUSES, json=CHINOOK)

    asked = await api.delete(f"{WAREHOUSES}/chinook")
    assert asked.status_code == 409
    plan = asked.json()["detail"]["plan"]
    assert plan["refs"] == ["main", "sales"] and plan["removal_id"]

    stale = await api.delete(f"{WAREHOUSES}/chinook", params={"confirm": "0" * 12})
    assert stale.status_code == 409
    assert "changed; review it again" in stale.json()["detail"]["message"]

    started = await api.delete(f"{WAREHOUSES}/chinook", params={"confirm": plan["removal_id"]})
    assert started.status_code == 200 and started.json()["steps"] == ["remove"]
    from praxis.api import server

    await server.app.state.jobs.job.task
    assert two_refs.refs["main"] == {} and two_refs.refs["sales"] == {}
    body = (await api.get("/api/onboarding/deployment")).json()
    assert body["warehouses"] == [] and body["pending_apply"] == {"chinook": {"removed": True}}


async def test_a_warehouse_being_removed_blocks_builds_new_refs_and_a_second_remove(api):
    from praxis.core import warehouses

    await api.post(WAREHOUSES, json=CHINOOK)
    await warehouses.begin_removal("chinook", [], ["main"])
    built = await api.post("/api/onboarding/pipeline/chinook/read", json={})
    assert built.status_code == 409 and "being removed" in built.json()["detail"]
    again = await api.delete(f"{WAREHOUSES}/chinook")
    assert again.status_code == 409 and "retry it" in again.json()["detail"]
    made = await api.post("/api/ide/refs", json={"name": "eu"})
    assert made.status_code == 409 and "being removed" in made.json()["detail"]


async def test_retry_is_only_for_a_removal_in_progress(api):
    import sqlalchemy as sa

    from praxis.core import db, warehouses

    await api.post(WAREHOUSES, json=CHINOOK)
    assert (await api.post(f"{WAREHOUSES}/chinook/remove/retry")).status_code == 409
    # `removing` with nothing confirmed: put back whole, and asked to remove it again.
    async with db.connect() as conn:
        await conn.execute(sa.update(db.warehouses).values(removing=1))
    refused = await api.post(f"{WAREHOUSES}/chinook/remove/retry")
    assert refused.status_code == 409 and "remove it again" in refused.json()["detail"]
    assert not (await warehouses.get("chinook")).removing


async def test_applied_forgets_removed_keys_and_checks_the_rest(api, monkeypatch):
    from praxis.api.onboarding import controller
    from praxis.core import deployment as connection

    checked = []

    async def reached(warehouse, timeout=0):
        checked.append(warehouse.key)
        return ""

    monkeypatch.setattr(controller.read, "reach", reached)
    await api.post(WAREHOUSES, json=CHINOOK)
    await connection.mark_pending("gone", removed=True)
    body = (await api.post("/api/onboarding/deployment/applied")).json()
    assert checked == ["chinook"]
    assert body["pending_apply"] == {}


@pytest.mark.parametrize("key", ["sales_eu", "default", "Chinook", "averyverylongkey"])
async def test_a_key_that_cannot_prefix_a_name_is_refused(api, key):
    refused = await api.post(WAREHOUSES, json={**CHINOOK, "key": key})
    assert refused.status_code == 400
    _, _, sources = api.stores
    assert await sources.current() is None


async def test_a_driver_that_cannot_share_cube_is_refused(api):
    for driver in ("jdbc", "materialize"):
        refused = await api.post(WAREHOUSES, json={**CHINOOK, "driver": driver})
        assert refused.status_code == 400, driver


async def test_a_variable_cube_reads_for_every_warehouse_is_refused_on_one(api):
    refused = await api.post(
        WAREHOUSES,
        json={**CHINOOK, "values": {**CHINOOK["values"], "CUBEJS_DB_QUERY_LIMIT": "10"}},
    )
    assert refused.status_code == 400
    assert "CUBEJS_DB_QUERY_LIMIT" in refused.json()["detail"]


async def test_a_new_warehouse_is_owed_to_the_running_deployment(api):
    body = (await api.post(WAREHOUSES, json=CHINOOK)).json()
    assert set(body["pending_apply"]) == {"chinook"}
    [warehouse] = body["warehouses"]
    assert warehouse["key"] == "chinook" and warehouse["label"] == "Chinook"
    assert "CUBEJS_DB_PASS" in warehouse["set_keys"]
    assert warehouse["secret_keys"] == ["CUBEJS_DB_PASS"]


async def test_the_first_password_is_written_into_one_file_and_never_stored(api):
    """Adding the first warehouse answers the whole compose file with what was typed written
    in, and that answer is the last place it exists: the row, the next read, and every later
    download leave the line blank."""
    from praxis.core import warehouses

    body = (await api.post(WAREHOUSES, json=CHINOOK)).json()
    assert 'CUBEJS_DS_CHINOOK_DB_PASS: "s3cret"' in body["handover"]["compose"]
    found = await warehouses.get("chinook")
    assert "CUBEJS_DB_PASS" not in found.settings and found.secrets == ["CUBEJS_DB_PASS"]
    again = await api.get("/api/onboarding/deployment")
    compose = (await api.get("/api/onboarding/deployment/semantic/compose")).text
    assert 'CUBEJS_DS_CHINOOK_DB_PASS: ""  # fill in' in compose
    assert "s3cret" not in compose and "s3cret" not in again.text


async def test_a_later_warehouse_is_handed_over_as_lines_to_add(api):
    """The file is already running with passwords in it that praxis no longer has, so a second
    warehouse is the lines to add by hand, never a file to replace it with."""
    await api.post(WAREHOUSES, json=CHINOOK)
    values = {**CHINOOK["values"], "CUBEJS_DB_PASS": "two"}
    body = (await api.post(WAREHOUSES, json={**CHINOOK, "key": "crm", "values": values})).json()
    handover = body["handover"]
    assert "compose" not in handover
    assert 'CUBEJS_DS_CRM_DB_PASS: "two"' in handover["lines"]
    assert handover["datasources"] == 'CUBEJS_DATASOURCES: "default,chinook,crm"'
    assert body["compose_lines"]["crm"][-1] == 'CUBEJS_DS_CRM_DB_PASS: ""  # fill in'
    assert body["compose_datasources"] == handover["datasources"]


async def test_the_handover_is_a_download_per_service(api):
    """The compose files are the whole interface to whoever runs these, and a download rather
    than a body the page renders — there is nothing to do with one but run it somewhere."""
    await api.post(WAREHOUSES, json=CHINOOK)

    for service in ("semantic", "sandbox"):
        response = await api.get(f"/api/onboarding/deployment/{service}/compose")
        assert response.status_code == 200, service
        assert "attachment" in response.headers["content-disposition"]
        assert "docker-compose.yml" in response.headers["content-disposition"]
        # The guard that matters: an unresolved variable reads as a complete file and dies at
        # `up` with compose's message about an environment nobody was told to set. A doubled
        # `$` is the deliberate escape, since compose interpolates config content too.
        assert "${" not in response.text, service
        assert "$" not in response.text.replace("$$", ""), service
        if service == "semantic":
            assert "CUBEJS_DS_CHINOOK_DB_NAME" in response.text

    assert (await api.get("/api/onboarding/deployment/nonsense/compose")).status_code == 404


async def test_nothing_is_running_after_adding_a_warehouse(api):
    """Adding stores settings; the addresses arrive later from whoever ran the compose
    file. So this state is neutral rather than unhealthy — a red dot on a deployment whose
    environment file has not been handed over yet is a bug report waiting to happen."""
    body = (await api.post(WAREHOUSES, json=CHINOOK)).json()
    assert body["deployed"] is False
    assert body["health"]["status"] == "not deployed"
    assert body["store_url"] == ""


async def test_both_addresses_are_not_finished_setup_without_a_model(api, answering):
    """Computed and not a column, because `CREATE TABLE IF NOT EXISTS` cannot add one. Setup now
    ends with a built model, so two answering addresses and an empty store is the state the
    wizard's last step is entered in — not the state it is finished in."""
    body = (await api.post(WAREHOUSES, json=CHINOOK)).json()
    assert (body["deployed"], body["onboarded"]) == (False, False)

    body = (
        await api.put("/api/onboarding/deployment", json={"store_url": "http://store:8000"})
    ).json()
    source = body["deployment"]
    assert (source["deployed"], source["onboarded"]) == (True, False), "the sandbox is still owed"

    body = (
        await api.put("/api/onboarding/deployment", json={"sandbox_url": "http://sb:8600"})
    ).json()
    assert body["deployment"]["onboarded"] is False, "the store holds no cubes yet"


async def test_an_address_that_does_not_answer_is_never_stored(api):
    """The check is what makes a typo recoverable: a stored-then-failed address is what makes a
    half-configured deployment look configured."""
    await api.post(WAREHOUSES, json=CHINOOK)

    body = (
        await api.put(
            "/api/onboarding/deployment", json={"store_url": "http://127.0.0.1:9/nothing-here"}
        )
    ).json()

    assert body["checked"]["semantic"]["ok"] is False
    assert body["deployment"]["store_url"] == ""
    assert body["deployment"]["deployed"] is False


async def test_editing_a_setting_keeps_what_was_built_and_owes_an_apply(api):
    """A changed host may be the same database moved, so what was built stays. What does not
    stay is the last check, which was about the old setting, and the running deployment now owes
    the new one."""
    from praxis.core import warehouses

    await api.post(WAREHOUSES, json=CHINOOK)
    await warehouses.save_step("chinook", "cubes", {"status": "done"})
    await warehouses.save_state("chinook", {"introspection": {"public": ["invoice"]}})
    check_id = await warehouses.start_check("chinook")
    await warehouses.finish_check("chinook", check_id, "ok", "")

    body = (
        await api.patch(
            f"{WAREHOUSES}/chinook", json={"values": {"CUBEJS_DB_NAME": "somewhere-else"}}
        )
    ).json()

    found = await warehouses.get("chinook")
    assert "cubes" in found.steps and found.state != {}
    assert found.settings["CUBEJS_DB_NAME"] == "somewhere-else"
    assert found.settings["CUBEJS_DB_HOST"], "a blank value keeps what is stored"
    assert found.secrets == ["CUBEJS_DB_PASS"], "an untouched password stays where it is"
    assert body["handover"]["lines"] == ['CUBEJS_DS_CHINOOK_DB_NAME: "somewhere-else"']
    assert body["handover"]["replace"] is False
    assert found.last_check == {}
    assert "chinook" in body["pending_apply"]


async def test_a_label_edit_owes_nothing(api):
    await api.post(WAREHOUSES, json=CHINOOK)
    from praxis.core import deployment as connection

    await connection.forget_pending(["chinook"])
    body = (await api.patch(f"{WAREHOUSES}/chinook", json={"label": "Music"})).json()
    assert body["warehouses"][0]["label"] == "Music"
    assert body["pending_apply"] == {}


async def test_a_new_driver_replaces_the_settings_and_forgets_the_build(api):
    """A different kind of database is a different database: nothing about the old one's tables
    or check means anything, and its settings are not merged into the new one's."""
    from praxis.core import warehouses

    await api.post(WAREHOUSES, json=CHINOOK)
    await warehouses.save_state("chinook", {"introspection": {"public": ["invoice"]}})
    changed = await api.patch(
        f"{WAREHOUSES}/chinook",
        json={"driver": "duckdb", "values": {"CUBEJS_DB_DUCKDB_DATABASE_PATH": "/data/x.db"}},
    )
    assert changed.status_code == 200, changed.text
    found = await warehouses.get("chinook")
    assert found.driver == "duckdb"
    assert found.settings == {"CUBEJS_DB_DUCKDB_DATABASE_PATH": "/data/x.db"}
    assert found.secrets == [], "the old database's password is not the new one's"
    assert found.state == {}


async def test_a_modelled_warehouse_keeps_its_driver(api):
    """Every generated name and quoted identifier was decided for the driver."""
    from praxis.core import warehouses

    await api.post(WAREHOUSES, json=CHINOOK)
    await warehouses.save_state("chinook", {"bodies": {"invoice": {}}})
    refused = await api.patch(f"{WAREHOUSES}/chinook", json={"driver": "mysql"})
    assert refused.status_code == 409
    assert (await warehouses.get("chinook")).driver == "postgres"


async def test_a_check_is_recorded_on_the_warehouse(api, monkeypatch):
    from praxis.api.onboarding import controller

    async def refused(warehouse, timeout=0):
        return "warehouse 'chinook' refused the connection: bad password"

    monkeypatch.setattr(controller.read, "reach", refused)
    await api.post(WAREHOUSES, json=CHINOOK)
    check = (await api.post(f"{WAREHOUSES}/chinook/check")).json()
    assert check["status"] == "failed" and "bad password" in check["detail"]
    assert check["started_at"] > 0
    listed = (await api.get(WAREHOUSES)).json()
    assert listed[0]["last_check"]["status"] == "failed"
    assert (await api.post(f"{WAREHOUSES}/nope/check")).status_code == 404


async def test_a_passing_check_settles_the_pending_apply(api, monkeypatch):
    from praxis.api.onboarding import controller

    async def reached(warehouse, timeout=0):
        return ""

    monkeypatch.setattr(controller.read, "reach", reached)
    await api.post(WAREHOUSES, json=CHINOOK)
    await api.post(f"{WAREHOUSES}/chinook/check")
    assert (await api.get("/api/onboarding/deployment")).json()["pending_apply"] == {}


async def test_a_variable_that_is_not_a_warehouse_setting_is_refused(api):
    """The one rule about a name, and what keeps arbitrary keys safe: everything else the
    compose file sets is CUBEJS_ without the DB, so a typed key cannot overwrite the API
    secret or dev mode."""
    await api.post(WAREHOUSES, json=CHINOOK)

    refused = await api.patch(
        f"{WAREHOUSES}/chinook", json={"values": {"CUBEJS_API_SECRET": "mine"}}
    )

    assert refused.status_code == 400
    assert "CUBEJS_API_SECRET" in refused.json()["detail"]


async def test_a_warehouse_that_cannot_open_is_refused_while_the_form_is_still_up(api):
    """The form asks for these and will not submit without them; this is the same rule on the
    near side of HTTP. Stored instead, it becomes a compose file that starts a deployment which
    then refuses every query — a failure two screens away from the box that caused it."""
    refused = await api.post(
        WAREHOUSES,
        json={"key": "pg", "driver": "postgres", "values": {"CUBEJS_DB_HOST": "db.internal"}},
    )

    assert refused.status_code == 400
    detail = refused.json()["detail"]
    assert "a database" in detail and "a user" in detail
    assert "CUBEJS_DB" not in detail, "a person reads this, and they typed into a box called User"

    _, _, sources = api.stores
    assert await sources.current() is None, "a warehouse that cannot open was stored anyway"


async def test_athenas_settings_are_aws_ones_and_still_accepted(api):
    """Athena is why the name rule allows a second prefix: its settings are AWS ones rather than
    database ones, so a single-prefix rule left the one warehouse on the list impossible to
    configure at all."""
    from praxis.core import warehouses

    stored = await api.post(
        WAREHOUSES,
        json={
            "key": "lake",
            "driver": "athena",
            "values": {
                "CUBEJS_AWS_KEY": "AKIA",
                "CUBEJS_AWS_SECRET": "shh",
                "CUBEJS_AWS_REGION": "us-east-1",
                "CUBEJS_AWS_S3_OUTPUT_LOCATION": "s3://results/",
            },
        },
    )

    assert stored.status_code == 200, stored.text
    found = await warehouses.get("lake")
    assert found.settings["CUBEJS_AWS_REGION"] == "us-east-1"
    assert found.secrets == ["CUBEJS_AWS_SECRET"]
    assert 'CUBEJS_DS_LAKE_AWS_SECRET: "shh"' in stored.json()["handover"]["compose"]


async def test_a_warehouse_the_portal_has_no_field_list_for_still_connects(api):
    """The free-form settings at the bottom of the form are the only way to connect something
    unlisted, so nothing here may require a set of keys it invented for it."""
    stored = await api.post(
        WAREHOUSES,
        json={
            "key": "metrics",
            "driver": "timescale",
            "values": {"CUBEJS_DB_URL": "postgres://db/metrics"},
        },
    )

    assert stored.status_code == 200, stored.text


async def test_there_is_no_way_to_rotate_the_secrets(api):
    """Rotating means re-rendering both compose files and re-running both deployments, since a
    container's environment cannot be changed in place. A button that silently stops everything
    answering was worse than no button."""
    await api.post(WAREHOUSES, json=CHINOOK)
    assert (await api.post("/api/onboarding/deployment/secrets")).status_code == 404


async def test_the_catalog_is_a_503_before_a_deployment_rather_than_a_500(api, monkeypatch):
    """503 and not 500, because it is the state every install starts in — nothing is broken.

    The browser must not treat it as fatal either: the data panel that answers it is the only way
    to configure one.
    """

    from praxis.api.support import state

    async def unconfigured(_app):
        raise HTTPException(503, "no Cube deployment is configured")

    monkeypatch.setattr(state, "cube", unconfigured)
    assert (await api.get("/api/ide/model/summary")).status_code == 503


async def test_a_stopped_store_is_a_sentence_not_a_500(api, monkeypatch):
    """A `StoreError` a route does not catch gets the app's handler rather than an "Internal
    Server Error": 503 for no answer, 502 for an answer that refused."""
    from praxis.api.support import state
    from praxis.modelstore.client import StoreError

    failure = StoreError("http://localhost:8000 did not answer")

    async def stopped(_app):
        raise failure

    monkeypatch.setattr(state, "cube", stopped)
    answer = await api.get("/api/ide/model/summary")
    assert answer.status_code == 503
    assert answer.json()["detail"] == "http://localhost:8000 did not answer"

    failure.status = 401
    assert (await api.get("/api/ide/model/summary")).status_code == 502, "not the store's 401"


# --- the editor's two routes -------------------------------------------------
# Both are thin mappings from a `workspace` refusal to a status code, so what is asserted is the
# mapping and nothing under it — the tiers themselves are covered in test_workspace.py, and the
# Cube leg is verified against a live deployment. These two cases are the ones that never reach
# the store, which is why they need no respx.


ALBUM_YML = """cubes:
  - name: shop_album
    sql_table: public.album
    data_source: shop
    measures:
      - name: count
        type: count
"""


@pytest.fixture
async def ide(api, monkeypatch, model_store, opening):
    """The editor routes on a fake store holding `main` and `edit`, with a deployment row so the
    default pointer can move. Patched on the controller, the one door every ide route opens a
    store through."""
    from praxis.api.ide import controller
    from praxis.core import deployment as connection
    from praxis.core import warehouses

    await connection.ensure()
    await connection.patch(store_url=STORE_URL)
    await warehouses.add(warehouses.Warehouse(key="shop", driver="postgres"))
    store = model_store(
        main={"cubes/shop/shop_album.yml": ALBUM_YML}, edit={"cubes/shop/shop_album.yml": ALBUM_YML}
    )
    store.pointer = None
    monkeypatch.setattr(controller, "open_store", opening(store))
    return store


async def test_main_is_edited_and_deployed_like_any_ref(api, ide):
    added = ALBUM_YML + "      - name: total\n        type: count\n"
    put = await api.put(
        "/api/ide/files/cubes/shop/shop_album.yml", json={"ref": "main", "text": added}
    )
    assert put.status_code == 200, put.text
    saved = await api.post("/api/ide/refs/main/deploy", json={})
    assert saved.status_code == 200, saved.text
    assert saved.json()["deployed"] is True and saved.json()["rev"] == 2
    assert "total" in ide.refs["main"]["cubes/shop/shop_album.yml"]


async def test_a_file_reads_with_its_origin_until_it_is_deployed(api, ide):
    """The editor shows each edit against what the ref served when the draft was opened, so the
    route answers both; a file the draft added has no origin."""
    path = "/api/ide/files/cubes/shop/shop_album.yml"
    added = ALBUM_YML + "      - name: total\n        type: count\n"
    await api.put(path, json={"ref": "edit", "text": added})
    body = (await api.get(path, params={"ref": "edit"})).json()
    assert (body["text"], body["origin"]) == (added, ALBUM_YML)

    await api.put(
        "/api/ide/files/views/shop/shop_new.yml", json={"ref": "edit", "text": "views: []\n"}
    )
    fresh = (await api.get("/api/ide/files/views/shop/shop_new.yml", params={"ref": "edit"})).json()
    assert fresh["origin"] is None

    await api.delete("/api/ide/files/views/shop/shop_new.yml", params={"ref": "edit"})
    assert (await api.post("/api/ide/refs/edit/deploy", json={})).json()["deployed"]
    body = (await api.get(path, params={"ref": "edit"})).json()
    assert body["origin"] == body["text"] == added


async def test_a_new_ref_is_a_copy_of_the_ref_asked_for_with_its_label(api, ide):
    ide.refs["edit"]["views/v.yml"] = "views: []\n"
    made = await api.post("/api/ide/refs", json={"name": "sales", "label": "Sales", "from": "edit"})
    assert made.status_code == 200, made.text
    assert ide.refs["sales"] == ide.refs["edit"]
    listed = {r["name"]: r for r in made.json()["refs"]}
    assert listed["sales"]["label"] == "Sales"
    assert listed["sales"]["created_from"] == "edit"


async def test_a_new_ref_with_no_source_copies_the_default(api, ide):
    assert (await api.post("/api/ide/refs", json={"name": "plain"})).status_code == 200
    assert ide.refs["plain"] == ide.refs["main"]


async def test_copying_a_ref_that_does_not_exist_is_a_410(api, ide):
    answered = await api.post("/api/ide/refs", json={"name": "ok", "from": "ghost"})
    assert answered.status_code == 410
    assert "ok" not in ide.refs


@pytest.mark.parametrize(
    ("name", "status"), [("Bad Name", 400), ("edit", 400), ("check-1a2b3c4d", 400)]
)
async def test_an_unusable_or_taken_name_is_refused(api, ide, name, status):
    assert (await api.post("/api/ide/refs", json={"name": name})).status_code == status


async def test_past_the_ref_limit_a_new_ref_is_refused(api, ide):
    from praxis.core import refs as ref_rows

    for n in range(ref_rows.MAX_REFS - 2):
        ide.refs[f"r{n}"] = {}
    answered = await api.post("/api/ide/refs", json={"name": "one-more"})
    assert answered.status_code == 409


async def test_the_refs_list_leaves_throwaways_out_and_lists_a_rejected_build_apart(api, ide):
    ide.refs["check-1a2b3c4d"] = {}
    ide.refs["probe-0a0b0c0d"] = {}
    body = (await api.get("/api/ide/refs")).json()
    assert [r["name"] for r in body["refs"]] == ["main", "edit"]
    assert body["rejected"] == ["check-1a2b3c4d"]
    assert body["default"] == "main"
    # A store ref with no row is shown under its own name.
    assert {r["name"]: r["label"] for r in body["refs"]} == {"main": "main", "edit": "edit"}


async def test_moving_the_default_moves_nothing_already_made(api, ide):
    made = (await api.post("/api/dashboard", json={"title": "Board"})).json()
    assert made["ref"] == "main", "a board is made on the default, by name"

    moved = (await api.post("/api/ide/refs/edit/default")).json()
    assert moved == {"moved": True, "default": "edit"}
    listed = (await api.get("/api/dashboard")).json()
    assert [b["ref"] for b in listed if b["id"] == made["id"]] == ["main"]
    later = (await api.post("/api/chats", json={})).json()
    assert later["ref"] == "edit", "what is made next starts on the new default"


async def test_the_default_just_moves(api, ide):
    moved = (await api.post("/api/ide/refs/edit/default")).json()
    assert moved["moved"] is True and moved["default"] == "edit"


async def test_the_default_and_main_cannot_be_deleted(api, ide):
    assert (await api.delete("/api/ide/refs/main?confirm=true")).status_code == 409
    await api.post("/api/ide/refs/edit/default")
    refused = await api.delete("/api/ide/refs/edit?confirm=true")
    assert refused.status_code == 409 and "default" in refused.json()["detail"]


async def test_deleting_a_ref_names_what_uses_it_and_moves_none_of_it(api, ide):
    from praxis.core import boards, transcript

    on = await transcript.create("q", "question", "edit")
    editor = await transcript.create("Editing edit", "model", "edit")
    await boards.create("Sales", "edit")

    asked = (await api.delete("/api/ide/refs/edit")).json()
    assert asked["deleted"] is False
    assert asked["uses"] == {"chats": 1, "boards": ["Sales"], "agents": [], "editor_chats": 1}
    assert "edit" in ide.refs

    done = (await api.delete("/api/ide/refs/edit?confirm=true")).json()
    assert done["deleted"] is True
    assert "edit" not in ide.refs
    assert (await transcript.get(on.id)).ref == "edit", "it asks for another ref when opened"
    assert await transcript.get(editor.id) is None, "editor chats go with their ref"


async def test_an_agent_moves_only_once_its_ref_is_gone(api, monkeypatch, cube):
    from praxis.agents import runner
    from praxis.api.support import state

    made = await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    assert made.status_code == 200, made.text
    agent_yml = runner.root() / "weekly" / "agent.yml"
    assert "ref: main" in agent_yml.read_text(), "made on the default, by name"
    held = await api.put("/api/agents/weekly/ref", json={"ref": "sales"})
    assert held.status_code == 409

    monkeypatch.setattr(state, "cube", refusing("main", cube))
    moved = await api.put("/api/agents/weekly/ref", json={"ref": "sales"})
    assert moved.status_code == 200, moved.text
    assert "ref: sales" in agent_yml.read_text()


async def test_the_file_editor_cannot_move_an_agent_off_a_ref_that_exists(
    api, monkeypatch, opening
):
    """Writing agent.yml is refused by the rule the move route keeps: a new description goes
    through, a new `ref:` only once the store says the old ref is deleted."""
    from praxis.agents import definition, runner
    from praxis.modelstore.client import StoreError

    deleted: set[str] = set()

    class Store:
        async def resolve(self, ref):
            if ref in deleted:
                raise StoreError(f"unknown ref {ref!r}", status=404)
            return ref

    monkeypatch.setattr(definition, "open_store", opening(Store()))
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    agent_yml = runner.root() / "weekly" / "agent.yml"
    described = await api.put(
        "/api/agents/weekly/files/agent.yml",
        json={"text": "title: Weekly\ndescription: Every Monday\nref: main\n"},
    )
    assert described.status_code == 200, described.text
    moved = await api.put(
        "/api/agents/weekly/files/agent.yml", json={"text": "title: Weekly\nref: sales\n"}
    )
    assert moved.status_code == 409 and "`main`" in moved.json()["detail"]
    assert "ref: main" in agent_yml.read_text()

    deleted.add("main")
    rescued = await api.put(
        "/api/agents/weekly/files/agent.yml", json={"text": "title: Weekly\nref: sales\n"}
    )
    assert rescued.status_code == 200, rescued.text
    assert "ref: sales" in agent_yml.read_text()


def refusing(gone: str, cube):
    """`state.cube` as it answers once `gone` is deleted: 410 for it, the fake for anything else."""

    async def accessor(_app, ref: str = ""):
        if ref == gone:
            raise HTTPException(410, f"unknown ref {gone!r}")
        return cube

    return accessor


async def test_a_board_whose_ref_is_gone_opens_and_moves_with_its_tiles(api, monkeypatch, cube):
    from praxis.api.support import state
    from praxis.core import boards

    board = await boards.create("Sales", "gone")
    await boards.add_tile(board.id, "Total", {"measures": ["sales.total"]}, {"type": "table"})
    monkeypatch.setattr(state, "cube", refusing("gone", cube))

    opened = (await api.get(f"/api/dashboard/{board.id}")).json()
    assert opened["ref_gone"] is True and opened["checks"]["available"] is False
    assert len(opened["tiles"]) == 1

    moved = await api.put(f"/api/dashboard/{board.id}/ref", json={"ref": "main"})
    assert moved.status_code == 200, moved.text
    assert (await boards.get(board.id)).ref == "main"
    held = await api.put(f"/api/dashboard/{board.id}/ref", json={"ref": "other"})
    assert held.status_code == 409, "on a ref that exists, a board with tiles stays put"


async def test_a_chat_whose_ref_is_gone_moves_though_it_was_asked_things(api, monkeypatch, cube):
    from praxis.api.support import state
    from praxis.core import transcript
    from praxis.core.events import Event

    chat = await transcript.create("q", "question", "gone")
    await transcript.append(chat.id, "t1", Event(type="done", data={}))
    assert (await api.put(f"/api/chats/{chat.id}/ref", json={"ref": "main"})).status_code == 409

    monkeypatch.setattr(state, "cube", refusing("gone", cube))
    moved = await api.put(f"/api/chats/{chat.id}/ref", json={"ref": "main"})
    assert moved.status_code == 200, moved.text
    assert (await transcript.get(chat.id)).ref == "main"


async def test_deleting_a_ref_a_build_is_writing_is_refused(api, ide):
    from praxis.core import jobs

    job = jobs.Job(id="j", steps=["cubes"], started_at=0.0, ref="edit")
    server.app.state.jobs.job = job
    try:
        refused = await api.delete("/api/ide/refs/edit?confirm=true")
    finally:
        job.done = True
    assert refused.status_code == 409 and "build" in refused.json()["detail"]


async def test_a_deploy_over_a_moved_ref_is_a_409_and_keeps_the_edit(api, ide):
    added = ALBUM_YML + "      - name: total\n        type: count\n"
    await api.put("/api/ide/files/cubes/shop/shop_album.yml", json={"ref": "edit", "text": added})
    await ide.put_model(
        "edit", {"cubes/shop/shop_album.yml": ALBUM_YML, "views/v.yml": "views: []\n"}, if_rev=1
    )
    answered = await api.post("/api/ide/refs/edit/deploy", json={})
    assert answered.status_code == 409
    assert "changed since you opened it" in answered.json()["detail"]
    listed = (await api.get("/api/ide/files?ref=edit")).json()
    assert listed["stale"] is True and listed["dirty"] == ["cubes/shop/shop_album.yml"]


async def test_a_draft_write_while_the_ref_is_deployed_is_busy_not_a_502(api, ide):
    from praxis.modelstore.editing import refs

    async with refs.held("edit"):
        answered = await api.put(
            "/api/ide/files/cubes/shop/shop_album.yml", json={"ref": "edit", "text": ALBUM_YML}
        )
    assert answered.status_code == 409 and "busy" in answered.json()["detail"]


async def test_a_deploy_cube_refuses_is_a_200_carrying_the_error(api, ide):
    added = ALBUM_YML + "      - name: total\n        type: count\n"
    await api.put("/api/ide/files/cubes/shop/shop_album.yml", json={"ref": "edit", "text": added})
    ide.refuse = "Compile errors: no"
    answered = await api.post("/api/ide/refs/edit/deploy", json={})
    assert answered.status_code == 200
    body = answered.json()
    assert (body["ok"], body["kind"], body["deployed"]) == (False, "rejected", False)
    assert "no" in body["compile_error"]


async def test_an_editor_chat_for_a_gone_ref_is_a_410(api, ide):
    assert (await api.post("/api/ide/chats", json={"ref": "gone"})).status_code == 410
    assert (await api.post("/api/ide/chats", json={"ref": "edit"})).status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/ide/model?ref=check-1a2b3c4d", None),
        ("GET", "/api/ide/files?ref=probe-0a0b0c0d", None),
        ("GET", "/api/ide/files/cubes/a.yml?ref=check-1a2b3c4d", None),
        ("PUT", "/api/ide/files/cubes/a.yml", {"ref": "check-1a2b3c4d", "text": "cubes: []"}),
        ("DELETE", "/api/ide/files/cubes/a.yml?ref=check-1a2b3c4d", None),
        ("POST", "/api/ide/check", {"ref": "check-1a2b3c4d"}),
        ("POST", "/api/ide/discard", {"ref": "check-1a2b3c4d"}),
        ("POST", "/api/ide/refs/check-1a2b3c4d/deploy", {}),
        ("POST", "/api/ide/refs/check-1a2b3c4d/default", None),
        ("DELETE", "/api/ide/refs/probe-db1-0a0b0c0d", None),
        ("POST", "/api/ide/chats", {"ref": "check-1a2b3c4d"}),
    ],
)
async def test_a_throwaway_ref_answers_as_if_absent(api, method, path, body):
    """Nobody names one: praxis makes and sweeps them underneath whatever is being edited."""
    answered = await api.request(method, path, json=body)
    assert answered.status_code == 404, answered.text


async def test_only_a_check_ref_has_a_rejected_model(api):
    for ref in ("main", "edit", "probe-0a0b0c0d"):
        assert (await api.get(f"/api/ide/refs/{ref}/rejected")).status_code == 404


async def test_a_path_that_is_not_a_model_file_is_a_400(api):
    """Refused where the bytes arrive, so a path Cube would ignore never reaches a draft."""
    await api.post("/api/onboarding/warehouses", json=CHINOOK)
    await api.stores[2].patch(store_url=STORE_URL)
    answered = await api.put(
        "/api/ide/files/notes/escape.txt", json={"ref": "edit", "text": "views: []"}
    )
    assert answered.status_code == 400


async def test_a_body_with_an_unknown_field_is_refused(api):
    """`extra="forbid"`: a renamed field in the browser has to fail loudly rather than act on a
    ref nobody meant."""
    await api.post("/api/onboarding/warehouses", json=CHINOOK)
    answered = await api.post("/api/ide/check", json={"ref": "edit", "files": {}})
    assert answered.status_code == 422
    answered = await api.post("/api/ide/refs/edit/deploy", json={"message": "x"})
    assert answered.status_code == 422


async def test_every_path_the_browser_calls_is_a_real_route():
    """The paths are the contract with `src/web/src/sources.ts`, and several of these have no
    behaviour test of their own — so a rename that misses one shows up as a 404 in the browser
    rather than here. Resolved against the routers rather than requested, so it asserts the
    surface without standing up a deployment."""
    from praxis.api import onboarding
    from praxis.api.ide import routes as ide

    surface = {
        (method, route.path)
        for router in (onboarding.router, onboarding.pipeline, ide.router)
        for route in router.routes
        for method in route.methods
    }
    called = {
        ("GET", "/api/onboarding/deployment"),
        ("PUT", "/api/onboarding/deployment"),
        ("GET", "/api/onboarding/warehouses"),
        ("POST", "/api/onboarding/warehouses"),
        ("PATCH", "/api/onboarding/warehouses/{key}"),
        ("POST", "/api/onboarding/warehouses/{key}/check"),
        ("GET", "/api/onboarding/warehouses/{key}/tables"),
        ("POST", "/api/onboarding/warehouses/{key}/closure"),
        ("GET", "/api/onboarding/deployment/{service}/compose"),
        ("GET", "/api/ide/model"),
        ("GET", "/api/ide/model/summary"),
        ("GET", "/api/ide/refs"),
        ("POST", "/api/ide/refs"),
        ("DELETE", "/api/ide/refs/{ref}"),
        ("POST", "/api/ide/refs/{ref}/default"),
        ("POST", "/api/ide/refs/{ref}/deploy"),
        ("GET", "/api/ide/refs/{ref}/rejected"),
        ("GET", "/api/ide/files"),
        ("GET", "/api/ide/files/{path:path}"),
        ("PUT", "/api/ide/files/{path:path}"),
        ("DELETE", "/api/ide/files/{path:path}"),
        ("POST", "/api/ide/discard"),
        ("POST", "/api/ide/check"),
        ("POST", "/api/ide/chats"),
        ("POST", "/api/ide/chats/{chat_id}/messages"),
        ("POST", "/api/onboarding/pipeline/{key}/{stage}"),
        ("GET", "/api/onboarding/pipeline/job"),
        ("GET", "/api/onboarding/pipeline/job/stream"),
        ("DELETE", "/api/onboarding/pipeline/job"),
    }
    assert not called - surface, f"the browser calls routes that do not exist: {called - surface}"


async def test_a_stage_name_is_validated_rather_than_accepted(api):
    """`POST /pipeline/{key}/{stage}` is as broad as two path parameters get, so it has to
    refuse anything that is not one of the four, and a warehouse that does not exist, rather
    than start a job named after it."""
    await api.post("/api/onboarding/warehouses", json=CHINOOK)
    assert (await api.post("/api/onboarding/pipeline/chinook/nonsense", json={})).status_code == 404
    assert (await api.post("/api/onboarding/pipeline/nope/read", json={})).status_code == 404


# --- the routes nothing else exercises ---------------------------------------
# A shape nothing asserts is a shape a refactor is free to change by accident. Each of these
# locks the keys the browser reads, not the machinery underneath — that has its own suite.
#
# The monkeypatches target the *importing* module's attribute rather than the defining module,
# because `from x import name` binds the name at import.


async def test_the_served_model_reports_entities_members_and_which_file_defined_each(
    api, monkeypatch, catalog
):
    """The data page's whole payload. `file` per entity is read from the store rather than
    guessed from `cubes/<name>.yml`, because a hand-edited model may put a cube anywhere."""
    from praxis.api.ide import routes

    async def files(ref="main"):
        return {"cubes/everything.yml": "cubes:\n  - name: orders\n  - name: customers\n"}

    async def served(*, ref="main"):
        return catalog

    monkeypatch.setattr(routes, "model_files", files)
    monkeypatch.setattr(routes, "served_catalog", served)

    body = (await api.get("/api/ide/model")).json()
    assert (body["serving"], body["error"]) == (True, "")
    assert set(body) == {"serving", "error", "counts", "unloaded", "entities"}

    orders = next(entity for entity in body["entities"] if entity["name"] == "orders")
    assert orders["file"] == "cubes/everything.yml", "the defining file is not read off the store"
    assert orders["is_view"] is False
    assert set(orders) >= {"name", "file", "is_view", "title", "description", "members"}
    assert {member["name"] for member in orders["members"]} >= {"count", "net_revenue", "status"}
    # `name` is the member id's last segment, shipped rather than split in the browser.
    assert all(member["id"].endswith(member["name"]) for member in orders["members"])

    # The view is what carries `exposed_by`, and a view's own members carry none.
    view = next(entity for entity in body["entities"] if entity["name"] == "revenue")
    assert view["is_view"] is True
    assert all(member["exposed_by"] == [] for member in view["members"])
    # Defined in a file but never served by Cube — the signal that a file did not compile.
    assert body["unloaded"] == []


async def test_the_served_model_still_answers_when_cube_is_down(api, monkeypatch):
    """One half being unreachable must not hide the other: the files are still readable and the
    editor has to keep working, so this is a 200 saying `serving: false`."""
    from praxis.api.ide import routes
    from praxis.modelstore.client import StoreError

    async def files(ref="main"):
        return {"cubes/orders.yml": "cubes:\n  - name: orders\n"}

    async def down(*, ref="main"):
        raise StoreError("connection refused", where="cube")

    monkeypatch.setattr(routes, "model_files", files)
    monkeypatch.setattr(routes, "served_catalog", down)

    body = (await api.get("/api/ide/model")).json()
    assert body["serving"] is False
    assert "connection refused" in body["error"]
    assert body["entities"] == []
    assert body["unloaded"] == ["cubes/orders.yml"], "a readable file is not reported as lost"


async def test_a_rejected_change_set_is_a_200_carrying_its_reasons(
    api, monkeypatch, model_store, opening
):
    """The editor renders errors in one banner, so a rejection is the *answer* and not a failed
    request. Splitting it across a 400 and a 200 would make one button read two code paths."""
    from praxis.api.ide import controller
    from praxis.modelstore.editing import workspace

    async def validate(store, ref, *, saved):
        return workspace.Verdict(
            ok=False,
            kind="rejected",
            reason="it does not compile",
            errors=["views/revenue.yml: no such member orders.nope"],
            warnings=["a tile reads this view"],
            compiled=False,
            compile_error="Member not found: orders.nope",
        )

    monkeypatch.setattr(controller, "open_store", opening(model_store(edit={})))
    monkeypatch.setattr(workspace, "validate", validate)

    answered = await api.post("/api/ide/check", json={"ref": "edit"})
    assert answered.status_code == 200, "a model Cube refuses is not a bad request"
    body = answered.json()
    assert body["ok"] is False
    assert body["compiled"] is False
    assert body["errors"] and body["warnings"]
    assert set(body) == {
        "ref",
        "ok",
        "errors",
        "warnings",
        "compiled",
        "compile_error",
        "member_errors",
        "impact",
    }
    assert body["impact"] is None, "nothing compiled, so there was no catalog to check against"


async def test_the_table_picker_reads_what_the_read_stage_cached(api):
    """Never the warehouse: this fires on every checkbox tick. `read` is false before anything has
    been read, which is what the picker shows its empty state from."""
    await api.post("/api/onboarding/warehouses", json=CHINOOK)
    body = (await api.get("/api/onboarding/warehouses/chinook/tables")).json()
    assert body["read"] is False
    assert body["schemas"] == []

    from praxis.core import warehouses

    await warehouses.save_state(
        "chinook",
        {
            "introspection": {
                "public": {
                    "tables": [
                        {
                            "name": "invoice",
                            "schema": "public",
                            "columns": [{"name": "id", "data_type": "integer"}],
                            "primary_key": ["id"],
                            "foreign_keys": [],
                        }
                    ]
                }
            }
        },
    )
    body = (await api.get("/api/onboarding/warehouses/chinook/tables")).json()
    assert body["read"] is True
    assert [schema["schema"] for schema in body["schemas"]] == ["public"]
    assert set(body) == {"read", "read_at", "truncated", "notes", "selection", "schemas"}


async def test_a_stored_result_pages_and_exports_with_labels(api):
    """The event carries only a head of the rows; this is where the rest is read from. The CSV
    header is labels and not member ids — a person reads a spreadsheet."""
    chat = (await api.post("/api/chats", json={})).json()
    columns = [
        {
            "id": "orders.status",
            "label": "Status",
            "kind": "dimension",
            "type": "string",
            "format": "",
            "align": "left",
        },
        {
            "id": "orders.count",
            "label": "Orders",
            "kind": "measure",
            "type": "number",
            "format": "",
            "align": "right",
        },
    ]
    rows = [
        {"orders.status": "paid", "orders.count": 3},
        {"orders.status": "open", "orders.count": 1},
    ]
    result_id = await api.stores[0].save_result(chat["id"], "turn-1", columns, rows)

    body = (await api.get(f"/api/results/{result_id}?offset=1&limit=1")).json()
    assert (body["row_count"], body["offset"]) == (2, 1)
    assert body["rows"] == [rows[1]], "the page is not sliced by offset and limit"

    exported = await api.get(f"/api/results/{result_id}/csv")
    assert exported.headers["content-type"].startswith("text/csv")
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.text.splitlines()[0] == "Status,Orders"

    assert (await api.get("/api/results/nope")).status_code == 404


async def test_agent_access_reports_the_token_and_a_config_for_the_address_it_was_asked_on(api):
    """`base_url` and not `settings.web_host`: reached over a tunnel, the settings pair still says
    127.0.0.1, which is a config that cannot work from wherever the person actually is."""
    from praxis.core.access import Access

    server.app.state.mcp = {"": Access(enabled=True, token="tok-abc")}

    body = (await api.get("/api/mcp")).json()
    assert body["enabled"] is True and body["ref"] == ""
    assert body["token"] == "tok-abc"
    assert body["url"] == "http://test/mcp"
    assert "tok-abc" in body["desktop"] and "tok-abc" in body["cli"]
    assert body["connections"] == [{"ref": "", "enabled": True}]
    assert {tool["name"] for tool in body["tools"]} == {
        "search_model",
        "run_query",
        "describe_model",
        "load_grounding",
    }

    off = await api.post("/api/mcp/enabled", json={"enabled": False})
    assert off.json() == {"enabled": False}
    assert server.app.state.mcp[""].enabled is False

    rotated = (await api.post("/api/mcp/rotate", json={})).json()
    assert rotated["token"] != "tok-abc"
    assert rotated["token"] in rotated["desktop"], "a new token beside a stale config block"


async def test_a_connection_per_ref_is_made_by_switching_it_on_and_names_its_ref(api, ide):
    from praxis.core import access

    server.app.state.mcp = {"": access.Access(enabled=True, token="tok-default")}
    unknown = await api.post("/api/mcp/enabled", json={"ref": "nope", "enabled": True})
    assert unknown.status_code == 404

    none_yet = (await api.get("/api/mcp?ref=edit")).json()
    assert none_yet["enabled"] is False and none_yet["token"] == ""
    on = await api.post("/api/mcp/enabled", json={"ref": "edit", "enabled": True})
    assert on.json() == {"enabled": True}
    made = (await api.get("/api/mcp?ref=edit")).json()
    assert made["token"] and "praxis-edit" in made["cli"]
    assert [c["ref"] for c in made["connections"]] == ["", "edit"]

    # Each token names its ref, and a disabled one names nothing.
    connections = server.app.state.mcp
    assert access.granted(connections, f"Bearer {made['token']}").ref == "edit"
    assert access.granted(connections, "Bearer tok-default").ref == ""
    assert access.granted(connections, "Bearer wrong") is None
    connections[""].enabled = False
    assert access.granted(connections, "Bearer tok-default") is None

    # Deleting the ref revokes its connection at once.
    assert (await api.delete("/api/ide/refs/edit?confirm=true")).status_code == 200
    assert "edit" not in server.app.state.mcp
    assert access.granted(server.app.state.mcp, f"Bearer {made['token']}") is None


# --- agents -------------------------------------------------------------------


async def test_a_new_agent_is_scaffolded_and_cannot_run_until_it_has_a_phase(api):
    """The honest starting state. An Agent created with an invented `01_something` would be a guess
    at the work, so a fresh one is refused a Run and says why."""
    made = await api.post(
        "/api/agents", json={"name": "weekly", "title": "Weekly revenue", "description": "Mondays."}
    )
    assert made.status_code == 200
    assert made.json()["title"] == "Weekly revenue"
    assert made.json()["ok"] is False, "no phases yet, so it does not run"

    listed = await api.get("/api/agents")
    assert [row["name"] for row in listed.json()] == ["weekly"]

    refused = await api.post("/api/agents/weekly/runs", json={"brief": "go"})
    assert refused.status_code == 422
    assert "nothing to run" in refused.json()["detail"]


async def test_an_agent_name_that_would_shadow_the_chat_surface_is_refused(api):
    """`/api/agents/chats` is a route, so `chats` cannot also be a folder name. The routers are
    registered narrowest-first, and this is the other half of keeping that true."""
    assert (await api.post("/api/agents", json={"name": "chats", "title": "x"})).status_code == 400
    assert (await api.post("/api/agents", json={"name": "Weekly", "title": "x"})).status_code == 400
    await api.post("/api/agents", json={"name": "weekly", "title": "x"})
    again = await api.post("/api/agents", json={"name": "weekly", "title": "x"})
    assert again.status_code == 409


async def test_a_definition_file_linked_out_of_the_agent_is_not_there(api, tmp_path_factory):
    """The route reads through `definition`, which resolves a symlink before it trusts a path."""
    from praxis.agents import runner

    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    outside = tmp_path_factory.mktemp("elsewhere") / "secret.txt"
    outside.write_text("not the agent's")
    (runner.root() / "weekly" / "_config" / "voice.md").symlink_to(outside)
    read = await api.get("/api/agents/weekly/files/_config/voice.md")
    assert read.status_code == 404
    assert (await api.get("/api/agents/weekly/files/runs/r1/run.json")).status_code == 400


async def test_writing_a_phase_reports_whether_the_agent_still_runs(api):
    """Every write is checked, and the answer is the same one the authoring agent is given — the
    route does not spell its own version of "is this an agent"."""
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})

    half = await api.put(
        "/api/agents/weekly/files/phases/01_pull/phase.yml",
        json={"text": "outputs: [revenue.csv]\n"},
    )
    assert half.status_code == 200
    assert half.json()["ok"] is False, "a phase with no CONTEXT.md cannot run"
    assert any("CONTEXT.md" in line for line in half.json()["errors"])

    whole = await api.put(
        "/api/agents/weekly/files/phases/01_pull/CONTEXT.md", json={"text": "Pull revenue."}
    )
    assert whole.json()["ok"] is True, whole.json()["errors"]

    detail = await api.get("/api/agents/weekly")
    assert detail.json()["phases"] == ["01_pull"]
    assert detail.json()["phases_detail"][0]["review"] == "required", "the Gate is the default"
    # The canvas draws from the same load, so it agrees that this Agent runs.
    graph = detail.json()["graph"]
    assert [block["id"] for block in graph["phases"]] == ["01_pull"]
    assert graph["phases"][0]["outputs"] == [{"file": "revenue.csv", "may_be_empty": False}]
    assert graph["errors"] == [] and graph["phases"][0]["errors"] == []


async def test_a_phase_that_does_not_parse_is_still_counted(api):
    """The list counts every phase the canvas draws, parsed or not. A broken phase is still one
    of the agent's phases; it is just one that cannot run."""
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    await api.put("/api/agents/weekly/files/phases/01_pull/phase.yml", json={"text": "inputs: [\n"})
    listed = next(a for a in (await api.get("/api/agents")).json() if a["name"] == "weekly")
    assert listed["phases"] == ["01_pull"] and listed["ok"] is False
    graph = (await api.get("/api/agents/weekly")).json()["graph"]
    assert [block["id"] for block in graph["phases"]] == listed["phases"]


async def test_a_canvas_edit_lands_and_a_refused_one_writes_nothing(api):
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    yml = "/api/agents/weekly/files/phases/01_pull/phase.yml"
    await api.put(yml, json={"text": "review: required  # pulls\noutputs: [revenue.csv]\n"})
    await api.put("/api/agents/weekly/files/phases/01_pull/CONTEXT.md", json={"text": "Pull."})

    landed = await api.patch(
        "/api/agents/weekly/phases/01_pull", json={"connect": [{"working": "brief.md"}]}
    )
    assert landed.status_code == 200 and landed.json()["ok"] is True
    after = (await api.get(yml)).text
    assert "- working: brief.md" in after and "# pulls" in after

    refused = await api.patch(
        "/api/agents/weekly/phases/01_pull",
        json={"connect": [{"working": "02_later/output/x.csv"}]},
    )
    assert refused.status_code == 422
    assert "names neither brief.md nor a Phase folder" not in refused.json()["detail"]
    assert "does not run before this one" in refused.json()["detail"]
    assert (await api.get(yml)).text == after, "a refused change writes nothing"

    missing = await api.patch(
        "/api/agents/weekly/phases/09_none", json={"connect": [{"working": "brief.md"}]}
    )
    assert missing.status_code == 422
    unknown = await api.patch("/api/agents/weekly/phases/01_pull", json={"review": "none"})
    assert unknown.status_code == 422, "a phase's settings change in the agent chat"


async def test_a_phase_is_inserted_after_its_proposal_and_a_waiting_run_holds_the_order(api):
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    base = "/api/agents/weekly/files/phases/01_pull"
    await api.put(f"{base}/phase.yml", json={"text": "outputs: [revenue.csv]\n"})
    await api.put(f"{base}/CONTEXT.md", json={"text": "Pull revenue."})
    first = {"op": "insert", "at": 1, "name": "scope"}

    proposal = await api.post("/api/agents/weekly/structure/proposal", json=first)
    assert proposal.status_code == 200
    assert proposal.json()["renames"] == [{"old": "01_pull", "new": "02_pull"}]
    assert (await api.get("/api/agents/weekly")).json()["phases"] == ["01_pull"], "a preview"

    applied = await api.post("/api/agents/weekly/structure", json=first)
    assert applied.status_code == 200
    assert (await api.get("/api/agents/weekly")).json()["phases"] == ["01_scope", "02_pull"]

    refused = await api.post("/api/agents/weekly/structure", json={**first, "name": "pull"})
    assert refused.status_code == 422 and "already called pull" in refused.json()["detail"]

    started = await api.post("/api/agents/weekly/runs", json={"brief": "last week"})
    assert started.status_code == 200
    held = await api.post(
        "/api/agents/weekly/structure", json={"op": "move", "phase": "01_scope", "at": 2}
    )
    assert held.status_code == 409 and "is paused at 01_scope" in held.json()["detail"]
    graph = (await api.get("/api/agents/weekly")).json()["graph"]
    assert graph["held"] == [held.json()["detail"]], "the canvas is told before it is refused"


async def test_a_run_folder_is_not_writable_as_an_agent_file(api):
    """The definition and the record of what ran share a folder and are not the same thing."""
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    refused = await api.put(
        "/api/agents/weekly/files/runs/r1/01_pull/output/a.md", json={"text": "hi"}
    )
    assert refused.status_code == 400
    assert "record of what ran" in refused.json()["detail"]


async def test_a_run_starts_at_phase_one_and_keeps_its_brief(api):
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    await api.put(
        "/api/agents/weekly/files/phases/01_pull/phase.yml",
        json={"text": "outputs: [revenue.csv]\n"},
    )
    await api.put(
        "/api/agents/weekly/files/phases/01_pull/CONTEXT.md", json={"text": "Pull revenue."}
    )

    started = await api.post("/api/agents/weekly/runs", json={"brief": "Focus on the EU region."})
    assert started.status_code == 200
    run_id = started.json()["run_id"]
    assert started.json()["current"] == "01_pull"

    detail = await api.get(f"/api/agents/weekly/runs/{run_id}")
    assert detail.json()["brief"] == "Focus on the EU region."
    assert detail.json()["status"] == "paused", "nothing runs until it is advanced"
    assert detail.json()["editable"] == "", "nothing is editable before a phase has produced"
    assert [p["dir_name"] for p in detail.json()["phases"]] == ["01_pull"]
    assert detail.json()["phases"][0]["output"] == []

    listed = await api.get("/api/agents/weekly/runs")
    assert [row["id"] for row in listed.json()] == [run_id]


async def test_an_agent_chat_starts_fresh_and_replaces_the_one_before(api):
    """The authoring chat keeps no history: each one is new, bound in the folder, and the chat
    it replaces is gone."""
    from praxis.core import transcript

    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    first = await api.post("/api/agents/chats", json={"agent": "weekly"})
    assert first.status_code == 200
    again = await api.post("/api/agents/chats", json={"agent": "weekly"})
    assert again.json()["chat_id"] != first.json()["chat_id"]
    assert (await api.get("/api/agents/weekly")).json()["chat_id"] == again.json()["chat_id"]
    assert await transcript.get(first.json()["chat_id"]) is None


async def test_a_missing_agent_or_run_is_a_404_not_a_traceback(api):
    assert (await api.get("/api/agents/nope")).status_code == 404
    assert (await api.get("/api/agents/nope/runs")).status_code == 404
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    assert (await api.get("/api/agents/weekly/runs/nope")).status_code == 404


async def test_a_purpose_under_a_subheading_is_found_and_a_numbered_step_is_not(api):
    """`## Goal` with its paragraph on the next line is one block, and the paragraph is the
    purpose, not the first numbered step under the heading."""
    await api.post("/api/agents", json={"name": "digest", "title": "Digest"})
    await api.put(
        "/api/agents/digest/files/phases/01_pull/phase.yml",
        json={"text": "tools: [query]\noutputs: [sales.csv]\n"},
    )
    await api.put(
        "/api/agents/digest/files/phases/01_pull/CONTEXT.md",
        json={
            "text": "# Phase 01_pull: Pull recent sales\n\n## Steps\n1. Read the brief.\n\n"
            "2. Inspect the brief.\n\n## Goal\nFetch a clean slice of recent sales.\n"
        },
    )
    run_id = (await api.post("/api/agents/digest/runs", json={"brief": ""})).json()["run_id"]

    plan = (await api.get(f"/api/agents/digest/runs/{run_id}")).json()["phases"][0]["plan"]
    assert plan["title"] == "Pull recent sales"
    assert plan["purpose"] == "Fetch a clean slice of recent sales."


async def test_a_run_says_what_each_phase_is_for_and_previews_what_it_made(api):
    """The Run page tells the story from these two answers: the plan from the Phase's folder, and
    each output's head with every row counted — not only the rows that fit in the head."""
    from praxis.agents import layout, runner

    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    await api.put(
        "/api/agents/weekly/files/phases/01_pull/phase.yml",
        json={"text": "tools: [query]\noutputs: [revenue.csv]\n"},
    )
    await api.put(
        "/api/agents/weekly/files/phases/01_pull/CONTEXT.md",
        json={"text": "# Pull revenue\n\nPull revenue by region for the week.\n\n- one\n"},
    )
    run_id = (await api.post("/api/agents/weekly/runs", json={"brief": ""})).json()["run_id"]

    plan = (await api.get(f"/api/agents/weekly/runs/{run_id}")).json()["phases"][0]["plan"]
    assert plan["title"] == "Pull revenue"
    assert plan["purpose"] == "Pull revenue by region for the week."
    assert plan["outputs"] == ["revenue.csv"] and plan["tools"] == ["query"]

    output = layout.phase_output(layout.run_dir(runner.root() / "weekly", run_id), "01_pull")
    output.mkdir(parents=True)
    rows = "".join(f"R{i},{i}\n" for i in range(120))
    (output / "revenue.csv").write_text("region,revenue\n" + rows)

    shown = await api.get(f"/api/agents/weekly/runs/{run_id}/preview/01_pull/output/revenue.csv")
    assert shown.status_code == 200
    assert shown.json()["kind"] == "table"
    assert shown.json()["columns"] == ["region", "revenue"]
    assert shown.json()["rows_total"] == 120, "every row is counted, not only the head"
    assert len(shown.json()["rows"]) < 120

    outside = await api.get(f"/api/agents/weekly/runs/{run_id}/preview/run.json")
    assert outside.status_code == 400, "only a phase's output is previewed"


async def test_a_run_is_deleted_with_its_folder_but_not_while_it_is_going(api, monkeypatch):
    """A going Run would keep writing into a folder that no longer exists, and its next
    `run.json` write would bring half of it back."""
    import asyncio

    from praxis.agents import layout, runner
    from praxis.api import server

    async def nothing(*args):
        return None

    monkeypatch.setattr(runner, "forget", nothing)
    await api.post("/api/agents", json={"name": "weekly", "title": "Weekly"})
    await api.put(
        "/api/agents/weekly/files/phases/01_pull/phase.yml",
        json={"text": "outputs: [a.md]\n"},
    )
    await api.put("/api/agents/weekly/files/phases/01_pull/CONTEXT.md", json={"text": "Pull."})
    run_id = (await api.post("/api/agents/weekly/runs", json={"brief": ""})).json()["run_id"]
    folder = layout.run_dir(runner.root() / "weekly", run_id)

    server.app.state.cancels[f"weekly/{run_id}"] = asyncio.Event()
    try:
        refused = await api.delete(f"/api/agents/weekly/runs/{run_id}")
    finally:
        server.app.state.cancels.pop(f"weekly/{run_id}")
    assert refused.status_code == 409
    assert folder.is_dir()

    removed = await api.delete(f"/api/agents/weekly/runs/{run_id}")
    assert removed.json() == {"removed": True}
    assert not folder.exists()
    assert (await api.get("/api/agents/weekly/runs")).json() == []


async def test_a_chat_and_a_board_choose_their_ref_only_while_empty(api):
    from praxis.core import boards, transcript
    from praxis.core.events import Event

    chat = (await api.post("/api/chats", json={"ref": "sales"})).json()
    assert chat["ref"] == "sales"
    assert (await api.put(f"/api/chats/{chat['id']}/ref", json={"ref": ""})).status_code == 200
    await transcript.append(chat["id"], "t1", Event(type="done", data={}))
    refused = await api.put(f"/api/chats/{chat['id']}/ref", json={"ref": "sales"})
    assert refused.status_code == 409 and (await transcript.get(chat["id"])).ref == ""

    board = (await api.post("/api/dashboard", json={"title": "B", "ref": "sales"})).json()
    assert board["ref"] == "sales"
    assert (await api.put(f"/api/dashboard/{board['id']}/ref", json={"ref": ""})).status_code == 200
    await boards.add_tile(board["id"], "T", {"measures": ["a.b"]}, {"type": "kpi"})
    assert (
        await api.put(f"/api/dashboard/{board['id']}/ref", json={"ref": "x"})
    ).status_code == 409
