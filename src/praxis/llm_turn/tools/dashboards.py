import json
from dataclasses import dataclass, field

from langchain.tools import tool

from ...core import boards
from ...modelstore import charts
from ...modelstore.catalog import Catalog
from ..session import QueryRecord
from .trace import end, start

EVENT_KEYS = frozenset({"tool", "call", "label", "ok", "note", "errors"})
"""Every key a dashboard tool's event may carry, asserted by a test. Nothing holding state
(`layout`, `spec`, `query`, `tiles`) may be added: the row is the truth and an event carries
only intent, which is what makes undo come from `layouts` being append-only."""


@dataclass
class DashboardContext:
    catalog: Catalog
    # The chat's ref as stored. A board it makes is on it, and a board on another ref is neither
    # listed, read nor changed: its stored queries name that ref's members, and a chat on one ref
    # sees only that ref's model.
    ref: str = ""
    # The chat's queries, the session's own list, so one run this turn is in it.
    executed: list[QueryRecord] = field(default_factory=list)


def _ref(name: str) -> str:
    return f"ref `{name}`" if name else "the default ref"


def build_dashboard_tools(ctx: DashboardContext) -> list:
    def looked_up(query: dict) -> str:
        """Why `query` cannot be a tile, when this chat answered it with a lookup: the stored
        query leaves the carried values out, so a tile of it would answer for every key, and a
        tile is one query, so it cannot do the lookup itself."""
        same = json.dumps(query, sort_keys=True)
        for record in ctx.executed:
            if record.lookup and json.dumps(record.query, sort_keys=True) == same:
                return (
                    "This query was answered with filter_from, narrowed by "
                    f"{record.lookup.get('values', 0):,} values of {record.lookup.get('column')} "
                    "from an earlier result, and a tile is one query that cannot carry them. "
                    "Saved as it is, it would answer for every key. Tell the user it cannot be "
                    "a tile, or save the query without that narrowing under a title that says so."
                )
        return ""

    async def own(dashboard_id: str) -> tuple[boards.Dashboard | None, str]:
        """The board, when it is on this chat's ref; otherwise None and why. A board on another
        ref answers as one that is not there, so nothing about it reaches this chat."""
        board = await boards.get(dashboard_id)
        if board is None or board.ref != ctx.ref:
            return None, (
                f"No dashboard with id {dashboard_id!r} on {_ref(ctx.ref)}, this chat's. "
                "Call list_dashboards."
            )
        return board, ""

    @tool
    async def list_dashboards() -> str:
        """List the dashboards on this chat's ref, with their ids. Call this before any other
        dashboard tool — every one of them takes an id, and ids are not guessable."""
        start("list_dashboards", "Reading the saved dashboards")
        saved = [board for board in await boards.list_dashboards() if board.ref == ctx.ref]
        end("list_dashboards", True, note=f"{len(saved)} saved")
        if not saved:
            return f"No dashboards on {_ref(ctx.ref)} yet. `create_dashboard` makes one."
        lines = []
        for board in saved:
            live = await boards.tiles(board.id)
            last = await boards.latest_run(board.id)
            when = "never refreshed" if last is None else f"last refreshed {last.started_at:.0f}"
            lines.append(
                f"- `{board.id}` {board.title!r} on {_ref(board.ref)} — {len(live)} tiles, {when}"
            )
        return "\n".join(lines)

    @tool
    async def read_dashboard(dashboard_id: str) -> str:
        """Show one dashboard's tiles — ids, titles, stored queries and charts — and its
        current layout. Call this before editing anything on it."""
        start("read_dashboard", "Reading a dashboard")
        board, refusal = await own(dashboard_id)
        if board is None:
            end("read_dashboard", False)
            return refusal
        live = await boards.tiles(dashboard_id)
        current = await boards.layout(dashboard_id)
        end("read_dashboard", True, note=f"{board.title} — {len(live)} tiles")

        out = [f"# {board.title}"]
        for tile in live:
            out.append(
                f"\n## `{tile.id}` {tile.title!r}\n"
                f"chart: {json.dumps(tile.chart)}\n"
                f"query: {json.dumps(tile.query)}"
            )
        if current:
            out.append(f"\n## layout (version {current['version']})\n{json.dumps(current['spec'])}")
        else:
            out.append("\n## layout\nNone saved — tiles render in creation order.")
        return "\n".join(out)

    @tool
    async def create_dashboard(title: str) -> str:
        """Create an empty dashboard. Add tiles to it with `add_tile`."""
        start("create_dashboard", f"Creating {title!r}")
        board = await boards.create(title, ctx.ref)
        end("create_dashboard", True, note=title)
        return (
            f"Created {title!r} with id `{board.id}` on {_ref(ctx.ref)}, this chat's. "
            "It has no tiles yet."
        )

    @tool
    async def add_tile(dashboard_id: str, title: str, query: dict, chart: dict) -> str:
        """Save a query and its chart as a tile. `chart` is {type, x, y, series, target}.
        Types: line, area, stacked_area, bar, stacked_bar, grouped_bar, hbar, donut, scatter,
        heatmap, gauge, sparkline, kpi, stat, table. stat, sparkline, area and stacked_area
        need a time grain on x; stacked and grouped bars and heatmap take a series (heatmap
        requires one, as its second axis); scatter needs a measure on x; gauge takes a target
        and one row. Checked but not executed — a tile shows data after a refresh."""
        start("add_tile", f"Adding {title!r}")
        board, refusal = await own(dashboard_id)
        if board is None:
            end("add_tile", False)
            return refusal

        if refusal := looked_up(query):
            end("add_tile", False, errors=[refusal])
            return refusal

        checked = charts.validate(query, chart, ctx.catalog)
        if not checked.ok:
            # A rejection is text to act on, exactly as the query gate returns.
            end("add_tile", False, errors=checked.errors)
            return "Tile rejected:\n" + "\n".join(f"- {error}" for error in checked.errors)

        tile = await boards.add_tile(
            dashboard_id, title, query, chart, time_member=checked.time_member
        )
        end("add_tile", True, note=title)
        out = f"Added {title!r} to {board.title!r} as `{tile.id}`."
        if checked.warnings:
            out += "\n\nWarnings:\n" + "\n".join(f"- {warning}" for warning in checked.warnings)
        return out

    @tool
    async def update_tile(
        tile_id: str, title: str = "", query: dict | None = None, chart: dict | None = None
    ) -> str:
        """Change a tile's title, its stored query, or its chart. Omitted arguments are left
        alone. A changed query or chart is re-checked the same way a new tile is."""
        start("update_tile", "Editing a tile")
        tile = await boards.tile(tile_id)
        board, _ = await own(tile.dashboard_id) if tile else (None, "")
        if tile is None or board is None:
            end("update_tile", False)
            return f"No tile with id {tile_id!r} on {_ref(ctx.ref)}. Call read_dashboard."

        # Validated as the pair it will become: a new chart has to suit the stored query,
        # and a new query has to still support the stored chart.
        if query is not None and (refusal := looked_up(query)):
            end("update_tile", False, errors=[refusal])
            return refusal
        time_member = None
        if query is not None or chart is not None:
            checked = charts.validate(
                query if query is not None else tile.query,
                chart if chart is not None else tile.chart,
                ctx.catalog,
            )
            if not checked.ok:
                end("update_tile", False, errors=checked.errors)
                return "Edit rejected:\n" + "\n".join(f"- {error}" for error in checked.errors)
            time_member = checked.time_member

        await boards.update_tile(
            tile_id,
            title=title or None,
            query=query,
            chart=chart,
            time_member=time_member,
        )
        end("update_tile", True, note=title or tile.title)
        return f"Updated {title or tile.title!r}."

    @tool
    async def remove_tile(tile_id: str) -> str:
        """Take a tile off a dashboard. Recoverable — the tile is hidden rather than
        destroyed, and reverting a layout that named it brings it back."""
        start("remove_tile", "Removing a tile")
        tile = await boards.tile(tile_id)
        board, _ = await own(tile.dashboard_id) if tile else (None, "")
        if tile is None or board is None:
            end("remove_tile", False)
            return f"No tile with id {tile_id!r} on {_ref(ctx.ref)}. Call read_dashboard."
        await boards.set_tile_deleted(tile_id)
        end("remove_tile", True, note=tile.title)
        return f"Removed {tile.title!r}. It can be restored by reverting to an earlier layout."

    @tool
    async def set_layout(dashboard_id: str, items: list[dict], note: str, columns: int = 2) -> str:
        """Rearrange a dashboard. `items` is an ordered list of {"tile": id, "span": n},
        `columns` is 1-3, and `note` says in a few words what the change was for. Tiles you
        leave out are appended rather than hidden, so a partial list is safe."""
        start("set_layout", note or "Rearranging")
        board, refusal = await own(dashboard_id)
        if board is None:
            end("set_layout", False)
            return refusal
        live = await boards.tiles(dashboard_id)
        if not live:
            end("set_layout", False)
            return f"{board.title!r} has no tiles to arrange."

        checked, errors = boards.validate_layout({"columns": columns, "items": items}, live)
        if checked is None:
            end("set_layout", False, errors=errors)
            return "Layout rejected:\n" + "\n".join(f"- {error}" for error in errors)

        version = await boards.save_layout(dashboard_id, checked, note=note)
        end("set_layout", True, note=note)
        placed = len(checked["items"])
        extra = placed - len(items)
        out = f"Saved layout version {version} of {board.title!r} — {placed} tiles."
        if extra > 0:
            out += f" {extra} you did not mention were appended rather than hidden."
        return out

    @tool
    async def revert_layout(dashboard_id: str, version: int) -> str:
        """Go back to an earlier layout. Appended as a new version rather than rewinding, so
        the history never shrinks and a revert is itself undoable."""
        start("revert_layout", f"Reverting to layout {version}")
        board, refusal = await own(dashboard_id)
        if board is None:
            end("revert_layout", False)
            return refusal
        old = await boards.layout(dashboard_id, version=version)
        if old is None:
            end("revert_layout", False)
            history = await boards.layout_history(dashboard_id)
            available = ", ".join(str(entry["version"]) for entry in history) or "none"
            return f"No layout version {version}. Saved versions: {available}."

        live = await boards.tiles(dashboard_id)
        # An old version can name a tile deleted since. Dropped rather than treated as an
        # error, because the version was valid when it was written and the alternative is a
        # revert that can never succeed.
        kept = [
            item
            for item in old["spec"].get("items", [])
            if any(tile.id == item.get("tile") for tile in live)
        ]
        dropped = len(old["spec"].get("items", [])) - len(kept)
        checked, errors = boards.validate_layout(
            {"columns": old["spec"].get("columns", 2), "items": kept}, live
        )
        if checked is None:
            end("revert_layout", False, errors=errors)
            return "Revert rejected:\n" + "\n".join(f"- {error}" for error in errors)

        saved = await boards.save_layout(
            dashboard_id, checked, note=f"reverted to version {version}"
        )
        end("revert_layout", True, note=f"back to version {version}")
        out = f"Reverted to version {version}, saved as version {saved}."
        if dropped:
            out += f" {dropped} tile(s) in that version no longer exist and were left out."
        return out

    return [
        list_dashboards,
        read_dashboard,
        create_dashboard,
        add_tile,
        update_tile,
        remove_tile,
        set_layout,
        revert_layout,
    ]
