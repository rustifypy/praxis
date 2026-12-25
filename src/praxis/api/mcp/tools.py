"""The MCP server itself: the four tools something else may call, and what they answer.

An entry point and not a controller — nothing in the portal calls these. `server.py` builds the
server, mounts its ASGI app at `/mcp`, and the request guard checks the bearer token before any of
it is reached.

Every tool reads its catalog off the portal's own `app.state.cube`, bound to the ref its token
names, so an MCP call cannot query a model the portal is not serving, nor another ref's.
**Read-only by construction**: `search_model`, `run_query`, `describe_model` and
`load_grounding` are the half of the query agent's vocabulary that writes nothing — no script
runs, no dashboard is authored, no model file is touched.

Rows come back inline because there is no second call that could ask for them: an MCP session does
not reliably outlive the request, so there is no chat to store a result under and nothing to
address it by.
"""

import json

from mcp.server.mcpserver import Context, MCPServer

from ...core import access, preferences, warehouses
from ...llm_turn.prompts import grounding_section
from ...llm_turn.retrieval import LexicalRetriever, render, render_certified
from ...modelstore import gate, grounding
from ...modelstore.definitions import warehouse_of
from ...modelstore.shape import columns_of
from ..support import state

INSTRUCTIONS = """Query the warehouses behind a Cube semantic layer.

Call `describe_model` once, first: it lists the warehouses and every cube and view in each (every
name starts with its warehouse's key), and the business rules that come with the model. Those
rules hold for every question; `load_grounding` reads the rules and skills it lists by name, when
one fits. One query reads one warehouse: a query whose members come from two is refused, so ask
each separately and combine the answers yourself.

Call `search_model` before every query: it returns the measure and dimension ids a question can
reach, and any certified query that fits, and queries are written against those ids rather than
against table or column names. `run_query` takes Cube JSON and returns rows with the SQL that
produced them. There is no SQL entry point — a query that does not pass the gate comes back as
an explanation of what to fix."""

# Rows returned inline: an MCP client pays per token as the local agent does, and the whole set
# is not addressable here — there is no chat to store it under.
PREVIEW_ROWS = 30


def build(app) -> MCPServer:
    # Reads its catalog off the portal's own `app.state.cube`, so an MCP call cannot query a
    # model the portal is not serving.
    mcp = MCPServer(name="praxis", instructions=INSTRUCTIONS)

    async def bound(ctx: Context):
        """The ref this call's token names, bound now. Asked per call rather than per session,
        so a connection switched off or deleted stops answering at once."""
        found = access.granted(app.state.mcp, (ctx.headers or {}).get("authorization", ""))
        if found is None:
            raise PermissionError("this connection was switched off or its ref deleted")
        return await state.cube(app, found.ref)

    @mcp.tool()
    async def search_model(question: str, ctx: Context) -> str:
        """Find the measures and dimensions available for a question. Returns member ids,
        types, notes, and the valid filter operators for each. Call this before building
        any query."""
        cube = await bound(ctx)
        catalog = await cube.catalog()
        hits = LexicalRetriever(catalog).search(question)
        if not hits:
            return "The semantic model is empty."
        held = await grounding.load(cube.store, cube.ref)
        return render(hits) + render_certified(held.matching(question))

    @mcp.tool()
    async def run_query(query: dict, ctx: Context) -> str:
        """Execute a Cube JSON query. Keys: measures, dimensions, timeDimensions, filters,
        segments, order, limit, offset. Returns rows and the SQL that produced them, or a
        rejection explaining what to fix."""
        cube = await bound(ctx)
        catalog = await cube.catalog()
        result = await gate.run(query, catalog, cube, preferences.current().max_rows)
        if not result.ok:
            return result.as_message()

        rows = result.rows or []
        columns = columns_of(query, catalog)
        head = rows[:PREVIEW_ROWS]
        body = {
            "columns": [
                {"id": column.id, "label": column.label, "kind": column.kind} for column in columns
            ],
            "rows": head,
            "rows_returned": len(head),
            "rows_total": len(rows),
            "sql": result.sql,
        }
        # Inline, because there is no second call that could ask for it: an MCP session does
        # not reliably outlive the request.
        out = json.dumps(body, indent=2, default=str)
        if result.warnings:
            out += "\n\nWarnings:\n" + "\n".join(f"- {warning}" for warning in result.warnings)
        return out

    @mcp.tool()
    async def describe_model(ctx: Context) -> str:
        """List the warehouses, and every cube and view in each with its member count. The map
        of what can be asked about at all, where search_model answers one question — and the
        business rules that hold for every question about it."""
        cube = await bound(ctx)
        catalog = await cube.catalog()
        if not catalog.entities:
            return "The semantic model is empty. Nothing is being served."
        rows = {row.key: row for row in await warehouses.listed()}
        grouped: dict[str, list[str]] = {}
        for entity in catalog.entities:
            kind = "view" if entity.is_view else "cube"
            note = f" — {entity.description}" if entity.description else ""
            # A prefix no warehouse has (a flat file from before warehouses) is outside them all.
            key = warehouse_of(entity.name)
            grouped.setdefault(key if key in rows else "", []).append(
                f"- {entity.name} ({kind}, {len(entity.members)} members){note}"
            )
        blocks = []
        for key in sorted(grouped):
            row = rows.get(key)
            head = (
                f"## Warehouse `{key}`"
                + (f" — {row.name}" if row else "")
                + (f": {row.description}" if row and row.description else "")
                if key
                else "## Outside every warehouse"
            )
            blocks.append("\n".join([head, *grouped[key]]))
        # The same section a chat's prompt carries: an MCP client has no system prompt of ours,
        # and this is the call the instructions send it to first.
        return "\n\n".join(blocks) + grounding_section(await grounding.load(cube.store, cube.ref))

    @mcp.tool()
    async def load_grounding(name: str, ctx: Context) -> str:
        """Read a rule or skill that comes with the model, by the name describe_model lists
        it under. Read one before planning an answer it fits."""
        cube = await bound(ctx)
        held = await grounding.load(cube.store, cube.ref)
        found = held.find(name)
        if found is None:
            names = ", ".join(f"`{a.name}`" for a in held.on_request) or "none"
            return f"No rule or skill is named {name!r}. These can be read: {names}."
        return f"# {'rule' if found.kind == 'rules' else 'skill'}: {found.name}\n\n{found.body}"

    return mcp
