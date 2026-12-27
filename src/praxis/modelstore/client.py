"""The model store's HTTP API and the Cube behind it, as the rest of this package wants it.

One service at one address. The store owns each ref's model *and* proxies Cube at
`/refs/{ref}/…`, minting Cube's JWT from the ref in the path — so there is one session, one token
and one error type here. Two clients to the same host would be two connection pools and two things
to catch for one deployment.

Two halves with two different manners, and the difference is load-bearing:

- The **model** half raises. A 4xx is the store refusing, and every caller of `files` or
  `put_model` wants that as an exception.
- The **query** half returns. Cube rejecting a query is the gate's raw material — it reaches the
  agent as text it can act on — so `compile` answers `ok=False` and only an unreachable
  deployment raises. `load` is the exception to the exception: `gate.execute` catches it and
  turns it into a refusal, so raising there costs nothing and keeps `LoadResult` free of an
  `ok` nobody would read.

`StoreError.where` says which half failed. It exists for `editing.workspace`, which reports "the
store refused this change" and "Cube did not answer" as different sentences from one `except`.

The store has no bulk read; one is fanned out and reassembled here so nothing above this tier
knows. It has no history either: a ref is its current model, replaced whole by `put_model`.

**The caches are the process's, not a session's.** Catalogs and files are kept by ref for a few
seconds, and every session reads the same map, so a save through one session is never followed
by a gate reading the old catalog through another. `put_model` and `delete_ref` clear their ref.
"""

import asyncio
import re
import secrets
import time
from dataclasses import dataclass, field

import httpx

from ..core import preferences
from ..core import refs as ref_rows
from ..core.deployenv import MODELSTORE_IMAGE
from ..core.deployment import MAIN, Deployment, current
from .catalog import Catalog
from .schema import CubeQuery

TIMEOUT_S = 20.0
# The store's validate waits up to 60 s for Cube to compile, so this sits above it.
COMPILE_TIMEOUT_S = 90.0
FILES_TTL_S = 5.0
CATALOG_TTL_S = 30.0

# Refs praxis makes for a moment and deletes: a model compiled before anything serves it
# (`check-`), and a warehouse read through probe cubes (`probe-`). Random, so two at once never
# share one; matched exactly, so a person's `check-x` is an ordinary ref. The optional middle
# part is a warehouse key.
THROWAWAY = re.compile(r"^(check|probe)-([a-z0-9]+-)?[0-9a-f]{8}$")


def throwaway(kind: str, key: str = "") -> str:
    """A fresh throwaway name: `check-1a2b3c4d`, or `probe-db1-1a2b3c4d` with a key."""
    return f"{kind}-{key + '-' if key else ''}{secrets.token_hex(4)}"


def hidden(name: str) -> bool:
    """A ref nobody names: refused wherever a person or a consumer gives a ref, and left out of
    every list of refs."""
    return bool(THROWAWAY.match(name))


# Cube's routes under the store's proxy. The ref is a path segment rather than a header: the
# store mints the JWT for whichever ref the route names, so there is nothing for a caller to
# sign or send.
ROUTES = {"sql": "sql", "load": "query", "meta": "meta"}

# Cube-bound, so all of these stay under the store's proxy cap: above it they can never elapse,
# and a slow query arrives as a 502 instead. Same rule for `Preferences.query_timeout_s`.
ADMIN_TIMEOUT_S = 10.0
POLL_EVERY_S = 2.0
POLL_TIMEOUT_S = 90.0
POLL_REQUEST_TIMEOUT_S = 15.0


class StoreError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, where: str = "store"):
        super().__init__(message)
        self.status = status
        # `store` or `cube`. The address is the same; what is behind it at that path is not.
        self.where = where

    @property
    def missing(self) -> bool:
        return self.status == 404


class RefBusy(StoreError):
    """Someone is saving this ref right now. A route answers 409 and asks to try again; a job
    waits instead. Held for one store request, so "a moment" is accurate."""

    def __init__(self, ref: str):
        super().__init__(f"{ref!r} is busy; try again in a moment", status=409)
        self.ref = ref


@dataclass
class Ref:
    name: str
    rev: int
    # Seconds since the epoch the ref was last written, or None when the store cannot say.
    last_touch: float | None = None


@dataclass(frozen=True)
class Put:
    """What a whole-model save did: the ref's rev afterwards, and whether anything changed. The
    store makes no new rev for a body equal to the current model."""

    rev: int
    changed: bool
    created: bool


# ref -> (checked_at, rev, files) and ref -> (read_at, catalog), keyed by (store, ref). One map
# for the whole process: see the module docstring.
_FILES: dict[tuple[str, str], tuple[float, int, dict[str, str]]] = {}
_CATALOGS: dict[tuple[str, str], tuple[float, Catalog]] = {}


def forget(root: str, ref: str) -> None:
    # Both caches, because a ref whose files moved is a ref whose compiled model moved.
    _FILES.pop((root, ref), None)
    _CATALOGS.pop((root, ref), None)


@dataclass
class CompileResult:
    ok: bool
    sql: str | None = None
    params: list | None = None
    error: str | None = None


@dataclass
class LoadResult:
    rows: list[dict]
    duration_ms: int
    # The dateRange Cube resolved, per time dimension. Relative ranges resolve at execution
    # time, so this is the only thing saying whether a refresh moved a tile's window.
    resolved_ranges: dict[str, list[str]] = field(default_factory=dict)


def _ref(body: dict) -> Ref:
    return Ref(
        name=str(body["ref"]),
        rev=int(body.get("rev") or 0),
        last_touch=float(body["last_touch"]) if body.get("last_touch") is not None else None,
    )


def explain(status: int, said: str) -> str:
    """The store's refusal as a sentence someone can act on.

    A 405 is the one worth rewording: it is an older store, without the whole-model save, and the
    fix is the image line in the hand-over. "unknown ref" from the store is a ref deleted, most
    often while something was still bound to it.
    """
    if status == 405:
        return (
            f"the model store is older than this praxis: move MODELSTORE_IMAGE to "
            f"{MODELSTORE_IMAGE} in the semantic hand-over and bring it up again ({said})"
        )
    if status == 404 and said.startswith("unknown ref: "):
        return f"the ref {said.removeprefix('unknown ref: ')!r} does not exist; it was deleted"
    if found := UNDECLARED.search(said):
        # Cube fails the whole ref, not one cube, so this is worth saying plainly.
        return (
            f"warehouse {found.group(1)!r} {NOT_DECLARED} — add its lines to the semantic "
            "compose file and run `docker compose up -d`, then retry"
        )
    if found := UNREACHABLE.search(said):
        return f"warehouse {found.group(1)!r} refused the connection: {said}"
    return said


# How `explain` says a data source is undeclared, which `wait_until_compiled` reads as final.
NOT_DECLARED = "is not in the running deployment yet"

# Cube's words for a cube naming a data source the deployment does not declare, and for one it
# declares but cannot connect to. Both carry the warehouse's key.
UNDECLARED = re.compile(r"The (\w+) data source is missing")
UNREACHABLE = re.compile(r"Unable to connect to the database \(\w[\w-]*#(\w+)\)")


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return explain(response.status_code, response.text[:300] or f"[{response.status_code}]")
    if isinstance(body, dict):
        said = str(body.get("error") or body.get("detail") or "")
        return explain(response.status_code, said[:300] or f"[{response.status_code}]")
    return explain(response.status_code, f"[{response.status_code}]")


def _error_of(body: dict) -> str:
    return str(body.get("error") or "") if isinstance(body, dict) else ""


def _error_text(body: dict, text: str, status: int) -> str:
    if error := _error_of(body):
        return explain(status, error[:600])
    return str(body or text)[:600] if status == 200 else f"[{status}] {text[:600]}"


class ModelStore:
    def __init__(self, url: str, token: str, *, timeout: float | None = None):
        self._root = url.rstrip("/")
        # An unset token is a first run, not a mistake, and normalises to no auth.
        self._token = token or ""
        # The session's own cap covers the model half, whose calls are small and local to the
        # store. Cube-bound calls pass their own — `Preferences.query_timeout_s` by default — so the
        # two bands are named at the call rather than decided by which object a caller built.
        self._client = httpx.AsyncClient(base_url=self._root, timeout=timeout or TIMEOUT_S)

    @classmethod
    def for_deployment(cls, deployment: Deployment, *, timeout: float | None = None):
        return cls(deployment.store_url, deployment.store_token, timeout=timeout)

    @property
    def root(self) -> str:
        return self._root

    def at(self, ref: str, *, timeout: float | None = None) -> "Bound":
        """This store, asked about one ref. What `gate`, `Session` and a refresh take.

        A store name, never `''`: resolving the default is `resolve`, once, by whoever binds."""
        return Bound(self, ref, timeout)

    async def resolve(self, name: str) -> str:
        """The store ref a consumer's ref name means.

        `''` is the default: the pointer, or `main` when the pointer names a ref the store no
        longer has, so a deleted default degrades to the ref that can never be deleted. A
        throwaway or a ref the store does not have is refused, as "unknown ref"."""
        if hidden(name):
            raise StoreError(f"unknown ref {name!r}", status=404)
        if name:
            try:
                await self.rev(name)
            except StoreError as exc:
                if exc.missing:
                    raise StoreError(f"unknown ref {name!r}", status=404) from None
                raise
            return name
        pointer = await ref_rows.default()
        if pointer == MAIN:
            return MAIN
        try:
            await self.rev(pointer)
        except StoreError as exc:
            if not exc.missing:
                raise
            return MAIN
        return pointer

    async def __aenter__(self) -> "ModelStore":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    # --- transport ----------------------------------------------------------

    async def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        """The model half. Raises on 4xx, because a refusal from the store is an error."""
        try:
            response = await self._client.request(method, path, headers=self._headers(), **kwargs)
        except httpx.RequestError as exc:
            raise StoreError(f"{self._root} did not answer: {exc}") from exc
        if response.status_code >= 400:
            raise StoreError(_detail(response), status=response.status_code)
        return response

    async def _ask(
        self, method: str, route: str, ref: str, *, json: dict | None = None, timeout: float | None
    ) -> tuple[int, dict, str]:
        """The query half. Returns the status rather than raising on it — Cube's rejection is
        the gate's material. Only a transport failure raises, so no caller has to know that
        `httpx.RequestError` does not subclass OSError."""
        try:
            response = await self._client.request(
                method,
                f"/refs/{ref}/{route}",
                json=json,
                headers=self._headers(),
                timeout=preferences.current().query_timeout_s if timeout is None else timeout,
            )
            body = response.json()
        except httpx.RequestError as exc:
            raise StoreError(f"{self._root} did not answer: {exc}", where="cube") from exc
        except ValueError:
            body = {}
        return response.status_code, body if isinstance(body, dict) else {}, response.text

    # --- refs ---------------------------------------------------------------

    async def refs(self) -> list[Ref]:
        return [_ref(body) for body in (await self._send("GET", "/refs")).json()]

    async def delete_ref(self, name: str) -> None:
        try:
            await self._send("DELETE", f"/refs/{name}")
        finally:
            forget(self._root, name)

    async def gone(self, ref: str) -> bool:
        """Whether the store says it no longer has `ref`. Blank means the default, which always
        resolves, so it is never gone. A store that does not answer has not said so: False, which
        is what keeps anything waiting on a deleted ref from moving on a guess."""
        if not ref:
            return False
        try:
            await self.resolve(ref)
        except StoreError as exc:
            return exc.missing
        except httpx.RequestError:
            return False
        return False

    async def rev(self, ref: str) -> int:
        return int((await self._send("GET", f"/refs/{ref}")).json()["rev"])

    # --- reading ------------------------------------------------------------

    async def tree(self, ref: str) -> tuple[int, list[str]]:
        """The ref's rev and its paths, without a single body: one request."""
        body = (await self._send("GET", f"/refs/{ref}/tree")).json()
        return int(body["rev"]), [entry["path"] for entry in body["files"]]

    async def files(self, ref: str, *, refresh: bool = False) -> dict[str, str]:
        # Past the TTL the rev is revalidated rather than the model refetched — one small
        # request instead of one per file.
        key = (self._root, ref)
        cached = _FILES.get(key)
        now = time.monotonic()
        if cached and not refresh:
            checked_at, at_rev, files = cached
            if now - checked_at < FILES_TTL_S:
                return dict(files)
            if await self.rev(ref) == at_rev:
                _FILES[key] = (now, at_rev, files)
                return dict(files)
        at_rev, paths = await self.tree(ref)
        bodies = await asyncio.gather(*(self.file(path, ref) for path in paths))
        files = dict(zip(paths, bodies, strict=True))
        _FILES[key] = (now, at_rev, files)
        return dict(files)

    async def file(self, path: str, ref: str) -> str:
        return (await self._send("GET", f"/refs/{ref}/files/{path}")).text

    # --- writing ------------------------------------------------------------

    async def put_model(self, ref: str, files: dict[str, str], *, if_rev: int | None) -> Put:
        """Replace the ref's whole model in one request, creating the ref when it is absent.

        `if_rev` is the rev the caller last read: 0 means "must not exist yet", None checks
        nothing. A mismatch is a 409 and the store writes nothing. One request is one snapshot
        and one rev, so a query sees the old model or the new one and never a mix -- which is
        the whole reason there is no per-file write.
        """
        try:
            body = (
                await self._send(
                    "PUT", f"/refs/{ref}/model", json={"files": files, "if_rev": if_rev}
                )
            ).json()
        finally:
            forget(self._root, ref)
        return Put(
            rev=int(body["rev"]),
            changed=bool(body.get("changed")),
            created=bool(body.get("created")),
        )

    async def validate(self, ref: str, *, timeout: float | None = None) -> tuple[bool, str, list]:
        """Does the ref's model compile: (ok, Cube's error, cube names). The store's own compile
        probe -- one request, which waits for the compile."""
        status, body, text = await self._ask(
            "POST", "validate", ref, timeout=COMPILE_TIMEOUT_S if timeout is None else timeout
        )
        if status == 200 and body.get("ok"):
            return True, "", list(body.get("cubes") or [])
        if status == 422:
            error = body.get("error")
            said = error.get("error") if isinstance(error, dict) else error
            return False, str(said or text)[:2000], []
        raise StoreError(_error_text(body, text, status), status=status, where="cube")

    # --- Cube, through the store --------------------------------------------

    async def catalog(
        self, ref: str, *, refresh: bool = False, timeout: float | None = None
    ) -> Catalog:
        key = (self._root, ref)
        read_at, cached = _CATALOGS.get(key, (0.0, None))
        if refresh or cached is None or time.monotonic() - read_at >= CATALOG_TTL_S:
            cached = Catalog.from_meta(await self._meta(ref, timeout=timeout))
            _CATALOGS[key] = (time.monotonic(), cached)
        return cached

    async def compile(
        self, query: CubeQuery, ref: str, *, timeout: float | None = None
    ) -> CompileResult:
        # Tier 3. A query Cube rejects comes back as ok=False — that is the gate's business;
        # only an unreachable container raises.
        status, body, text = await self._ask(
            "POST", ROUTES["sql"], ref, json={"query": query.to_payload()}, timeout=timeout
        )
        if status != 200 or _error_of(body):
            return CompileResult(ok=False, error=_error_text(body, text, status))
        sql = body.get("sql") or {}
        raw = sql.get("sql") if isinstance(sql, dict) else sql
        head, params = (raw[0], raw[1]) if isinstance(raw, list) and len(raw) > 1 else (raw, None)
        return CompileResult(ok=True, sql=head, params=params)

    async def load(self, query: CubeQuery, ref: str, *, timeout: float | None = None) -> LoadResult:
        started = time.perf_counter()
        status, body, text = await self._ask(
            "POST", ROUTES["load"], ref, json={"query": query.to_payload()}, timeout=timeout
        )
        # Cube reports some failures as 200 with an `error` key and no `data`, so reading rows off
        # such a body turns a failed query into one that matched nothing.
        if status != 200 or _error_of(body):
            raise StoreError(_error_text(body, text, status), status=status, where="cube")

        # The window Cube resolved, read off the query it echoes back. Defensively: a tile
        # that cannot label its window is cosmetic, and raising here would fail the query.
        ranges: dict[str, list[str]] = {}
        for time_dimension in (body.get("query") or {}).get("timeDimensions") or []:
            member = time_dimension.get("dimension")
            window = time_dimension.get("dateRange")
            if member and isinstance(window, list) and len(window) == 2:
                ranges[str(member)] = [str(window[0]), str(window[1])]

        return LoadResult(
            rows=body.get("data", []),
            duration_ms=int((time.perf_counter() - started) * 1000),
            resolved_ranges=ranges,
        )

    async def wait_until_compiled(
        self, ref: str, *, timeout: float = POLL_TIMEOUT_S, every: float = POLL_EVERY_S
    ) -> Catalog:
        # A booting container refuses connections and answers slowly, so neither is terminal;
        # a compile error is.
        deadline = asyncio.get_running_loop().time() + timeout
        last = "no response"
        while asyncio.get_running_loop().time() < deadline:
            try:
                meta = await self._meta(ref, timeout=POLL_REQUEST_TIMEOUT_S)
            except StoreError as exc:
                # Cube names the offending file in a compile error, and waiting out the deadline
                # would throw that away; an undeclared data source stays undeclared until someone
                # runs the compose file. Anything else is a container still coming up.
                said = str(exc)
                if "Compile errors" in said or "Error: " in said or NOT_DECLARED in said:
                    raise
                last = str(exc)[:300]
            else:
                if "cubes" in meta:
                    compiled = Catalog.from_meta(meta)
                    _CATALOGS[(self._root, ref)] = (time.monotonic(), compiled)
                    return compiled
                last = str(meta)[:300]
            await asyncio.sleep(every)
        raise StoreError(f"no compiled model within {timeout:.0f}s — {last}", where="cube")

    async def _meta(self, ref: str, *, timeout: float | None = None) -> dict:
        status, body, text = await self._ask("GET", ROUTES["meta"], ref, timeout=timeout)
        if status != 200 or _error_of(body):
            raise StoreError(_error_text(body, text, status), status=status, where="cube")
        return body


@dataclass(frozen=True)
class Bound:
    """A store and one ref. Everything that queries is pinned to a ref for its whole life —
    a chat, a dashboard, a model being checked — so they take this rather than passing
    the same string to every call and eventually passing two different ones.

    The model half is deliberately absent: a save goes through a throwaway ref first, and a view
    pinned to one ref would have to break its own pinning to do it.
    """

    store: ModelStore
    ref: str
    timeout: float | None = None

    @property
    def root(self) -> str:
        return self.store.root

    async def catalog(self, *, refresh: bool = False) -> Catalog:
        return await self.store.catalog(self.ref, refresh=refresh, timeout=self.timeout)

    async def compile(self, query: CubeQuery) -> CompileResult:
        return await self.store.compile(query, self.ref, timeout=self.timeout)

    async def load(self, query: CubeQuery) -> LoadResult:
        return await self.store.load(query, self.ref, timeout=self.timeout)

    async def wait_until_compiled(
        self, *, timeout: float = POLL_TIMEOUT_S, every: float = POLL_EVERY_S
    ) -> Catalog:
        return await self.store.wait_until_compiled(self.ref, timeout=timeout, every=every)


def for_deployment(deployment: Deployment, *, timeout: float | None = None) -> ModelStore:
    return ModelStore.for_deployment(deployment, timeout=timeout)


async def open_store(*, timeout: float | None = None) -> ModelStore:
    deployment = await current()
    if deployment is None or not deployment.store_url:
        raise StoreError("no model store is configured")
    return for_deployment(deployment, timeout=timeout)


async def model_files(ref: str = "") -> dict[str, str]:
    """A ref's model files; `''` is the default ref. Two absences mean "no model here" and
    answer empty: no store configured, and a ref the store does not have. A configured store
    that does not answer still raises -- an outage reported as an empty model would silently
    drop the model an agent is bound by."""
    deployment = await current()
    if deployment is None or not deployment.store_url:
        return {}
    try:
        async with for_deployment(deployment) as store:
            return await store.files(await store.resolve(ref))
    except StoreError as exc:
        if not exc.missing:
            raise
        return {}


async def served_catalog(*, ref: str = "", timeout: float = ADMIN_TIMEOUT_S) -> Catalog:
    """What Cube serves for a ref; `''` is the default ref."""
    async with await open_store() as store:
        return await store.at(await store.resolve(ref), timeout=timeout).catalog()
