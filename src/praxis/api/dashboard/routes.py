"""The nine dashboard routes.

`/{dashboard_id}` is a path parameter, so every fixed-segment route stays above it —
`test_surface.py` asserts the ordering.
"""

from fastapi import APIRouter, HTTPException, Request

from ...core import boards, refs
from ...modelstore.client import StoreError
from ..support import state
from . import controller
from .dto import Layout, NewDashboard, Rebind, Rename

router = APIRouter(prefix="/api/dashboard")


@router.get("")
async def list_dashboards() -> list[dict]:
    """Every board with its tile count and when it was last refreshed."""
    return await controller.listing()


@router.post("")
async def create_dashboard(body: NewDashboard) -> dict:
    """An empty board on the ref asked for, or the default as it is now, stored by name. It has no
    tiles until the agent adds some."""
    return (await boards.create(body.title, await refs.pinned(body.ref))).__dict__


@router.get("/{dashboard_id}")
async def read_dashboard(dashboard_id: str, request: Request) -> dict:
    """The whole board: tiles, layout, the last run's rows and the deltas against the one
    before it, plus a compile pass so a model rebuild that broke a tile is a banner on arrival."""
    board = await boards.get(dashboard_id)
    if board is None:
        raise HTTPException(404, f"no dashboard with id {dashboard_id!r}")
    try:
        cube = await state.cube(request.app, board.ref)
    except HTTPException as exc:
        if exc.status_code != 410:
            raise
        cube = None
    found = await controller.read(dashboard_id, cube)
    if found is None:
        raise HTTPException(404, f"no dashboard with id {dashboard_id!r}")
    return found


@router.patch("/{dashboard_id}")
async def rename_dashboard(dashboard_id: str, body: Rename) -> dict:
    await boards.rename(dashboard_id, body.title)
    return {"ok": True}


@router.put("/{dashboard_id}/ref")
async def rebind_dashboard(dashboard_id: str, body: Rebind, request: Request) -> dict:
    """Choose the ref a board's tiles are asked of, before its first tile. Fixed after that,
    since every tile was checked against it -- unless its ref was deleted, when the next
    refresh compiles every tile against the one chosen instead."""
    board = await boards.get(dashboard_id)
    tiled = board is not None and await state.gone(request.app, board.ref)
    if not await boards.rebind(dashboard_id, body.ref, tiled=tiled):
        raise HTTPException(409, "a board's ref is fixed once it has a tile")
    return {"ok": True}


@router.delete("/{dashboard_id}")
async def delete_dashboard(dashboard_id: str) -> dict:
    await boards.delete_dashboard(dashboard_id)
    return {"ok": True}


@router.post("/{dashboard_id}/refresh")
async def refresh_dashboard(dashboard_id: str, request: Request) -> dict:
    """Run every tile. Atomic: all of them compile, or none of them execute."""
    # An unknown board still runs, and reports itself failed (`controller.run`).
    board = await boards.get(dashboard_id)
    try:
        return await controller.run(
            dashboard_id, await state.cube(request.app, board.ref if board else "")
        )
    except StoreError as exc:
        # 502 rather than 500: Cube being down is not this server malfunctioning, and the
        # message is what the button shows.
        raise HTTPException(502, f"Cube is not answering: {exc}") from exc


@router.post("/{dashboard_id}/layout")
async def set_layout(dashboard_id: str, body: Layout) -> dict:
    """Place the tiles. The same validator the agent's `set_layout` runs, so the browser and
    the model cannot disagree about what a legal layout is."""
    checked, errors = boards.validate_layout(body.spec, await boards.tiles(dashboard_id))
    if checked is None:
        raise HTTPException(400, "; ".join(errors))
    version = await boards.save_layout(dashboard_id, checked, note=body.note)
    return {"version": version, "spec": checked}
