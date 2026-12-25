from dataclasses import dataclass, field

import httpx
import pytest

from praxis.core.config import settings
from praxis.core.deployment import MAIN, Deployment
from praxis.modelstore.catalog import Catalog
from praxis.modelstore.client import CompileResult, LoadResult, ModelStore, Put, Ref, StoreError
from praxis.modelstore.schema import CubeQuery


@pytest.fixture(autouse=True)
def scratch_data_dir(monkeypatch, tmp_path_factory):
    """Nothing may reach the developer's own ~/.praxis. The deployment row lives in
    praxis.db and `open_client` reads it, so an unpinned data dir would point a test at a
    real Cube.

    `agents_dir` is pinned for a sharper version of the same reason: it is *relative* by design, so
    it resolves against whatever directory the tests were started from — which is this repository,
    where `agents/` holds real agents somebody wrote. An unpinned one would have tests creating and
    deleting them.
    """
    monkeypatch.setattr(settings, "data_dir", str(tmp_path_factory.mktemp("data")))
    monkeypatch.setattr(settings, "agents_dir", str(tmp_path_factory.mktemp("agents")))


@pytest.fixture(autouse=True)
def no_overrides(monkeypatch):
    """The developer's own `.env` must not decide a test. Every setting that overrides a stored
    preference starts unset, and nothing is held from an earlier test's database; a test that
    wants an override sets it."""
    from praxis.core import preferences

    for name in type(settings).model_fields:
        if name not in ("data_dir", "agents_dir", "web_host", "web_port"):
            monkeypatch.setattr(settings, name, None)
    preferences.forget()


@pytest.fixture(autouse=True)
def fresh_process_state():
    """The client's caches and the save locks are the process's, so one test's catalog or held
    lock must not reach the next."""
    from praxis.modelstore import client
    from praxis.modelstore.editing import refs

    client._FILES.clear()
    client._CATALOGS.clear()
    refs._LOCKS.clear()


@pytest.fixture
def deployment() -> Deployment:
    return Deployment(
        store_url="http://localhost:8000",
        store_token="w" * 40,
        api_secret="s" * 40,
    )


META = {
    "cubes": [
        {
            "name": "orders",
            "type": "cube",
            "measures": [
                {"name": "orders.count", "type": "count"},
                {
                    "name": "orders.net_revenue",
                    "type": "sum",
                    "meta": {"ai_context": "default revenue measure"},
                },
            ],
            "dimensions": [
                {"name": "orders.status", "type": "string"},
                {
                    "name": "orders.created_at",
                    "type": "time",
                    "granularities": [{"name": "month"}, {"name": "day"}],
                },
            ],
            "segments": [{"name": "orders.paid_only"}],
        },
        {
            "name": "customers",
            "type": "cube",
            "measures": [{"name": "customers.count", "type": "count"}],
            "dimensions": [{"name": "customers.country", "type": "string"}],
        },
        {
            "name": "revenue",
            "type": "view",
            "description": "Revenue and order volume.",
            # Cube emits `aliasMember` on every view member — it is the only thing in
            # /v1/meta that says which cube member a view re-exports.
            "measures": [
                {"name": "revenue.count", "type": "count", "aliasMember": "orders.count"},
                {
                    "name": "revenue.net_revenue",
                    "type": "sum",
                    "aliasMember": "orders.net_revenue",
                },
            ],
            "dimensions": [
                {
                    "name": "revenue.status",
                    "type": "string",
                    "aliasMember": "orders.status",
                },
                {
                    "name": "revenue.created_at",
                    "type": "time",
                    "granularities": [{"name": "month"}],
                    "aliasMember": "orders.created_at",
                },
            ],
        },
    ]
}


@pytest.fixture
def catalog() -> Catalog:
    return Catalog.from_meta(META)


@dataclass
class FakeCube:
    """The second adapter at the Cube seam — a `Bound` with no HTTP. Anything taking a
    session (`gate`, `Session`, `dashboards.refresh`, `EditContext`) takes one in a test."""

    served: Catalog
    root: str = "http://localhost:4000/cubejs-api"
    """Part of the seam now: the catalog route reports which address the session is on."""
    sql: str = "SELECT 1"
    rows: list[dict] = field(default_factory=list)
    resolved_ranges: dict[str, list[str]] = field(default_factory=dict)
    refuse: str = ""
    """Non-empty: compile fails the way Cube refusing a member does."""
    fail_load: str = ""
    """Non-empty: compile succeeds and execution breaks — the `failed` half of the split."""
    down: str = ""
    """Non-empty: every call raises, the way a stopped container does."""
    compiled: list[dict] = field(default_factory=list)
    loaded: list[dict] = field(default_factory=list)
    """Kept apart so "every tile compiled before any executed" is an assertion."""

    def _answering(self) -> None:
        if self.down:
            raise StoreError(self.down, where="cube")

    async def catalog(self, *, refresh: bool = False) -> Catalog:
        self._answering()
        return self.served

    async def compile(self, query: CubeQuery) -> CompileResult:
        self._answering()
        self.compiled.append(query.to_payload())
        if self.refuse:
            return CompileResult(ok=False, error=self.refuse)
        return CompileResult(ok=True, sql=self.sql, params=[])

    async def load(self, query: CubeQuery) -> LoadResult:
        self._answering()
        self.loaded.append(query.to_payload())
        if self.fail_load:
            raise StoreError(self.fail_load, where="cube")
        return LoadResult(
            rows=list(self.rows), duration_ms=7, resolved_ranges=dict(self.resolved_ranges)
        )


@pytest.fixture
def cube(catalog) -> FakeCube:
    return FakeCube(served=catalog)


class Refs(dict):
    """The fake's refs: a dict of name -> files that tests read and write directly, and also
    awaitable as the real `store.refs()` listing, which is what `workspace.sweep` calls."""

    def __init__(self, store, initial):
        super().__init__(initial)
        self._store = store

    async def __call__(self) -> list[Ref]:
        if self._store.fail:
            raise StoreError(self._store.fail)
        return [
            Ref(
                name=name,
                rev=self._store.revs.get(name, 1),
                last_touch=self._store.touched.get(name),
            )
            for name in self
        ]


class FakeStore:
    """Refs as dicts of path -> text, with the real store's rules: `put_model` replaces a ref
    whole and is the only mutation, `if_rev` is checked, a body equal to the ref makes no new
    rev, and a deleted ref keeps its rev counter.

    `refuse` is Cube's error for every compile (empty: it compiles). `served` turns a ref's files
    into the catalog Cube would serve, for the impact checks; by default nothing. `pointer` is
    the default ref; None reads `core.refs`, as the real `resolve` does.

    `puts`, `made` and `dropped` record what happened, so a test can assert that a save created
    and deleted its check ref without inspecting `refs` for absence.
    """

    def __init__(self, **refs: dict[str, str]):
        self.refs = Refs(self, {name: dict(files) for name, files in refs.items()})
        self.revs = dict.fromkeys(refs, 1)
        self.puts: list[tuple[str, int | None]] = []
        self.made: list[str] = []
        self.dropped: list[str] = []
        self.touched: dict[str, float] = {}
        self.fail = ""
        self.refuse = ""
        self.served = lambda files: Catalog([])
        self.pointer: str | None = MAIN

    def _answering(self) -> None:
        if self.fail:
            raise StoreError(self.fail)

    async def files(self, ref: str, *, refresh: bool = False) -> dict[str, str]:
        self._answering()
        if ref not in self.refs:
            raise StoreError(f"unknown ref: {ref}", status=404)
        return dict(self.refs[ref])

    async def file(self, path: str, ref: str) -> str:
        files = self.refs.get(ref) or {}
        if path not in files:
            raise StoreError("no such file", status=404)
        return files[path]

    async def tree(self, ref: str) -> tuple[int, list[str]]:
        self._answering()
        if ref not in self.refs:
            raise StoreError(f"unknown ref: {ref}", status=404)
        return self.revs.get(ref, 1), sorted(self.refs[ref])

    async def rev(self, ref: str) -> int:
        self._answering()
        if ref not in self.refs:
            raise StoreError(f"unknown ref: {ref}", status=404)
        return self.revs.get(ref, 1)

    async def resolve(self, name: str) -> str:
        if name or self.pointer is None:
            # The real rules, reading the pointer from `core.refs` when it is not pinned here.
            return await ModelStore.resolve(self, name)  # type: ignore[arg-type]
        return self.pointer if self.pointer in self.refs else MAIN

    async def put_model(self, ref: str, files: dict[str, str], *, if_rev: int | None) -> Put:
        self._answering()
        exists = ref in self.refs
        current = self.revs.get(ref, 0) if exists else 0
        if if_rev is not None and if_rev != current:
            if if_rev and not exists:
                raise StoreError(f"unknown ref: {ref}", status=404)
            raise StoreError(f"{ref} is at rev {current}, not {if_rev}", status=409)
        self.puts.append((ref, if_rev))
        if exists and self.refs[ref] == files:
            return Put(current, changed=False, created=False)
        self.refs[ref] = dict(files)
        self.revs[ref] = self.revs.get(ref, 0) + 1
        if not exists:
            self.made.append(ref)
        return Put(self.revs[ref], changed=True, created=not exists)

    async def validate(self, ref: str, *, timeout: float | None = None):
        self._answering()
        return (not self.refuse, self.refuse, [] if self.refuse else ["album"])

    async def catalog(self, ref: str, *, refresh: bool = False, timeout=None) -> Catalog:
        self._answering()
        if ref not in self.refs:
            raise StoreError(f"unknown ref: {ref}", status=404, where="cube")
        return self.served(self.refs[ref])

    async def delete_ref(self, name: str) -> None:
        self._answering()
        if name not in self.refs:
            # 404 is what the real store answers, and a save relies on `missing` to tell
            # "there was nothing to clear" from "it would not go".
            raise StoreError(f"unknown ref: {name}", status=404)
        # The rev counter stays, as the store keeps it: a recreated ref continues from it.
        del self.refs[name]
        self.dropped.append(name)


@pytest.fixture
def model_store():
    """The FakeStore class, so a test can build the refs it needs without importing across
    test modules — `tests/` is not a package."""
    return FakeStore


@pytest.fixture
async def api(tmp_path, monkeypatch, cube):
    """The whole app, with its state wired to a tmp database and a fake Cube.

    Here rather than in one test module because two of them drive the HTTP surface now:
    `test_http` asserts behaviour and `test_payloads` snapshots what comes back.

    `app.state` is populated directly rather than by running the lifespan, because the real one
    opens `~/.praxis` — everything here is under tmp_path.
    """
    from praxis.api import server
    from praxis.api.support import state
    from praxis.core import boards, db, jobs, transcript
    from praxis.core import deployment as connection

    # The stores read `settings.db_path`, so pointing the setting is the whole of what keeps
    # these routes off the real ~/.praxis.
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    await db.create_tables()

    server.app.state.jobs = jobs.Runner()
    server.app.state.health = None
    server.app.state.cube = cube
    server.app.state.cube_key = None
    # The routes ask for the session through `state.cube`, which rebuilds it when the row's
    # address moves. Patching the accessor is what hands them the fake instead — and it only
    # works because the routes call `state.cube(app)` through the module rather than binding the
    # function at import. Anything that moves this code has to keep doing that.
    monkeypatch.setattr(state, "cube", handing_over(cube))
    server.app.state.cancels = {}
    server.app.state.approvals = {}
    server.app.state.always = set()
    server.app.state.saver = None
    server.app.state.mcp = {}

    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        cookies={server.COOKIE: server.TOKEN},
    ) as client:
        client.stores = (transcript, boards, connection)  # type: ignore[attr-defined]
        yield client


def handing_over(cube):
    """The `state.cube` accessor, handing over a fake. Module-level because the `api` fixture
    itself needs it; a test that wants it asks for the `opening` fixture's sibling below."""

    async def accessor(_app, ref: str = ""):
        return cube

    return accessor


@pytest.fixture
def opening():
    """A stand-in for `open_store`, which is awaited *and then* entered — `async with await
    open_store() as store`. Both halves have to be faked or the route gets a coroutine where it
    expects a client.

    A fixture rather than an importable function because `tests/` is not a package, which is the
    same reason `model_store` hands over a class."""

    def make(store):
        class Opened:
            async def __aenter__(self):
                return store

            async def __aexit__(self, *exc):
                return None

        # Whatever the real one takes (`timeout=`), ignored: there is no connection to time.
        async def opener(**_kwargs):
            return Opened()

        return opener

    return make
