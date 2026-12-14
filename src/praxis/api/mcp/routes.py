"""The access routes, each about one ref's connection (`''` is the default's).

All read `app.state.mcp` — the in-memory connections the request guard also tests — and hand them
to the controller. Read here rather than in the controller because it is request state, and a
controller that reached into `app.state` would be a controller that needs an app to be tested.
"""

from fastapi import APIRouter, HTTPException, Request

from ...modelstore.client import hidden
from ..ide import controller as ide
from . import controller
from .dto import AccessStatus, Enabled, RotatedToken, Toggle, Which

router = APIRouter(prefix="/api/mcp")


@router.get("", response_model=AccessStatus)
async def read_access(request: Request, ref: str = "") -> AccessStatus:
    """One connection's switch and token, the tool list, a ready-made config for each kind of
    client, and which refs have a connection. Refuses nothing — whether access is enabled is a
    field on the answer, not a status code."""
    return await controller.panel(
        request.app.state.mcp, ref, request.app.state.mcp_server, str(request.base_url)
    )


@router.post("/enabled", response_model=Enabled)
async def set_access_enabled(body: Toggle, request: Request) -> Enabled:
    """Turn one ref's connection on or off, and store it; on, for a ref with none, makes one.
    Takes effect on the next request: the guard reads the same in-memory copy this writes."""
    if body.ref and body.enabled and body.ref not in request.app.state.mcp:
        # A connection to a ref the store does not have would answer every call with an error.
        async with ide.store() as store:
            names = {found.name for found in await store.refs() if not hidden(found.name)}
        if body.ref not in names:
            raise HTTPException(404, f"no ref named {body.ref!r}")
    return await controller.set_enabled(request.app.state.mcp, body.ref, body.enabled)


@router.post("/rotate", response_model=RotatedToken)
async def rotate_access_token(body: Which, request: Request) -> RotatedToken:
    """Mint a new token for one connection and return it with both configs rebuilt around it.
    Invalidates every config already pasted anywhere — that is the point of it, not a side
    effect."""
    found = request.app.state.mcp.get(body.ref)
    if found is None:
        raise HTTPException(404, f"no connection for {body.ref or 'the default ref'}")
    return await controller.rotate(found, str(request.base_url))
