import json
from dataclasses import asdict

from langchain.tools import tool
from pydantic import BaseModel, Field

from ...core import transcript
from ...core.config import settings
from ...modelstore import gate, lookup
from ...modelstore.charts import MAX_POINTS, chart_for, validate_spec
from ...modelstore.definitions import warehouse_of
from ...modelstore.shape import Column, columns_of, describe_query
from ..retrieval import LexicalRetriever, render, render_certified
from ..session import QueryRecord, Session
from .trace import ask, end, start

EVENT_KEYS = frozenset(
    {
        "tool",
        "label",
        "call",
        "ok",
        "hits",
        "errors",
        "query",
        "sql",
        "rows_total",
        "columns",
        "result_id",
        "chart",
        "preview",
        "duration_ms",
        "warnings",
        "lookup",
        "note",
    }
)
"""Every key a query tool's event may carry, asserted by a test. Unlike the other three
toolsets these do carry state — a replayed transcript draws the table and the chart from
`tool_end` alone, which is what `preview`, `columns` and `chart` are for."""


class FilterFrom(BaseModel):
    """Where `run_query` takes a filter's values from: a column of an earlier result."""

    result_id: str = Field(description="The id run_query reported for the earlier result.")
    column: str = Field(description="A dimension column of that result, holding the keys.")
    member: str = Field(description="The dimension in this query's warehouse with the same keys.")


def build_query_tools(
    session: Session, preview_rows: int = 30, event_rows: int = MAX_POINTS
) -> list:
    retriever = LexicalRetriever(session.catalog)

    @tool
    def search_model(question: str) -> str:
        """Find the measures and dimensions available for a question. Returns member
        ids, types, notes, and the valid filter operators for each. Call this before
        building any query."""
        start("search_model", question)
        hits = retriever.search(question)
        certified = session.grounding.matching(question)
        end(
            "search_model",
            True,
            hits=len(hits),
            note=", ".join(f"certified {a.name}" for a in certified),
        )
        if not hits:
            return "The semantic model is empty."
        return render(hits) + render_certified(certified)

    async def carried(filter_from: FilterFrom) -> tuple[dict | None, dict, str]:
        """The filter `filter_from` asks for, what the step records about it, and a refusal.

        Only in a chat: the values come off a result stored with it, and crossing warehouses
        needs someone to say the two columns match, which is asked mid-step."""
        if session.approvals is None or not session.chat_id:
            return None, {}, "filter_from works only in a chat, where the user can be asked."
        result_id, column, member = filter_from.result_id, filter_from.column, filter_from.member
        if not (result_id and column and member):
            return None, {}, "filter_from needs result_id, column and member."
        record = next((r for r in session.executed if r.result_id == result_id), None)
        stored = await transcript.result(result_id) if record else None
        if record is None or stored is None or stored.get("chat_id") != session.chat_id:
            return None, {}, f"No result {result_id!r} in this chat. Use an id run_query reported."
        planned = lookup.plan(
            stored["rows"],
            stored.get("columns") or record.columns,
            record.row_count,
            column=column,
            member=member,
            catalog=session.catalog,
            max_rows=session.max_rows,
            max_values=settings.lookup_max_values,
        )
        recorded = {
            "result_id": result_id,
            "column": column,
            "member": member,
            "values": planned.values,
        }
        if planned.refusal:
            return None, recorded, planned.refusal
        if planned.across:
            recorded["across"] = [
                warehouse_of(column.split(".")[0]),
                warehouse_of(member.split(".")[0]),
            ]
        if planned.across and (column, member) not in session.matched:
            choice = await ask(
                session.approvals,
                session.asking,
                session.cancel,
                tool="run_query",
                label="match two warehouses",
                question=(
                    f"Is {column} ({recorded['across'][0]}) the same key as {member} "
                    f"({recorded['across'][1]})? {planned.values:,} values would be looked up."
                ),
            )
            if choice == "no":
                return (
                    None,
                    recorded,
                    (
                        f"The user said {column} and {member} are not the same key. Ask which "
                        "column in the second warehouse matches, or answer from each warehouse "
                        "separately."
                    ),
                )
            session.matched.add((column, member))
            # On the step it allowed, which is how a later turn knows not to ask again.
            recorded["confirmed"] = True
        elif planned.across:
            recorded["confirmed"] = True
        return planned.filter, recorded, ""

    @tool
    async def run_query(query: dict, filter_from: FilterFrom | None = None) -> str:
        """Execute a Cube JSON query. Keys: measures, dimensions, timeDimensions,
        filters, segments, order, limit, offset. Returns rows and a result id, or a rejection
        explaining what to fix.

        filter_from answers across two warehouses, which one query cannot join: every distinct
        value of an earlier result's column becomes an equals filter on a member here, read
        straight from the stored result — never type the values into filters yourself. Across
        warehouses the user is asked once whether the two columns are the same key."""
        start("run_query", describe_query(query, session.catalog), query=query)
        extra, recorded, refused = (None, {}, "")
        if filter_from:
            extra, recorded, refused = await carried(filter_from)
            if refused:
                end("run_query", False, query=query, lookup=recorded, errors=[refused])
                return refused
        asked = query
        if extra:
            asked = {**query, "filters": [*(query.get("filters") or []), extra]}
        result = await gate.run(asked, session.catalog, session.client, session.max_rows)

        if not result.ok:
            session.rejected.append({"query": query, "errors": result.errors})
            # A rejection is a normal step in the trace, not an error event — the agent
            # reads the reason and retries, and the user should see that it happened.
            end("run_query", False, query=query, lookup=recorded, errors=result.errors)
            return result.as_message() + "\n\nFix the query and call run_query again."

        rows = result.rows or []
        # `asdict` for the columns, which are dataclasses; `model_dump` for the chart, which
        # is a pydantic model because `set_chart` is handed one by the agent.
        columns = [asdict(column) for column in columns_of(query, session.catalog)]
        picked = chart_for(query, session.catalog, rows)
        chart = picked.model_dump() if picked else None
        # The handle the browser fetches the whole result by. The event carries only a
        # head of the rows — enough to render a table the moment a transcript replays,
        # without putting a 5000-row payload through the event log on every reload.
        result_id = ""
        if session.chat_id:
            result_id = await transcript.save_result(
                session.chat_id, session.turn_id, columns, rows
            )
        end(
            "run_query",
            True,
            # Repeated from tool_start so a turn can be rebuilt from tool_end alone — see
            # `llm_turn.session.replay`.
            query=query,
            sql=result.sql,
            rows_total=len(rows),
            columns=columns,
            result_id=result_id,
            chart=chart,
            preview=rows[:event_rows],
            duration_ms=result.duration_ms,
            warnings=result.warnings,
            # The query as the model wrote it, with the lookup beside it rather than its values
            # inlined: thousands of ids in the event log on every reload say nothing.
            lookup=recorded,
            note=(
                f"filtered by {recorded['values']:,} values from an earlier result"
                if recorded
                else ""
            ),
        )
        session.executed.append(
            QueryRecord(
                query=query,
                sql=result.sql,
                row_count=len(rows),
                duration_ms=result.duration_ms,
                warnings=result.warnings,
                columns=columns,
                result_id=result_id,
                lookup=recorded,
            )
        )
        head = f"{len(rows)} rows in {result.duration_ms}ms. Result id: {result_id or 'none'}."
        if recorded:
            head += (
                f" Filtered by {recorded['values']:,} values of {recorded['column']} from result "
                f"{recorded['result_id']}."
            )
        if len(rows) >= session.max_rows:
            head += (
                f" This reached the {session.max_rows:,}-row limit, so it may be cut off: it "
                "cannot feed a filter_from."
            )
        if result.warnings:
            head += "\n" + result.as_message()
        if not rows and recorded:
            return head + (
                f"\nNone of the {recorded['values']:,} looked-up values matched. Before answering "
                "zero, check the two columns hold keys in the same form: run a small query on "
                f"{recorded['member']} and compare its values with the earlier result's "
                f"{recorded['column']} (case, padding, prefixes, codes against names). If they "
                "differ, say so and ask which column matches rather than reporting zero."
            )
        if not rows:
            return head + "\nNo data matched. Check filters before concluding the answer is zero."
        shown = rows[:preview_rows]
        body = json.dumps(shown, indent=2, default=str)
        if len(rows) > preview_rows:
            body += f"\n... {len(rows) - preview_rows} more rows not shown"
        return f"{head}\n\n{body}"

    @tool
    def set_chart(spec: dict) -> str:
        """Replace the chart drawn for the most recent result. Rarely needed — one is
        already chosen from the query's shape. Keys: type (line, area, stacked_area, bar,
        stacked_bar, grouped_bar, hbar, donut, scatter, heatmap, gauge, sparkline, kpi,
        stat), x, y (measure column ids), series, target (gauge only). Use the ids
        run_query reported."""
        start("set_chart", f"Charting as {spec.get('type', '?')}")
        if not session.executed:
            end("set_chart", False)
            return "No query has run yet, so there is nothing to chart."

        columns = [Column(**raw) for raw in session.executed[-1].columns]
        checked, errors = validate_spec(spec, columns)
        if checked is None:
            # A rejection is text the agent can act on, exactly as the query gate does.
            end("set_chart", False, errors=errors)
            listed = ", ".join(f"{column.id} ({column.kind})" for column in columns)
            return (
                "Chart rejected:\n"
                + "\n".join(f"- {error}" for error in errors)
                + f"\n\nColumns in this result: {listed}"
            )

        end("set_chart", True, chart=checked.model_dump())
        return f"The result is now drawn as a {checked.type} chart."

    @tool
    def explain_last_query() -> str:
        """Show the SQL Cube generated for the most recent successful query."""
        start("explain_last_query", "Reading the last query")
        end("explain_last_query", bool(session.executed))
        if not session.executed:
            return "No query has run yet."
        last = session.executed[-1]
        return f"```json\n{json.dumps(last.query, indent=2)}\n```\n\n```sql\n{last.sql}\n```"

    return [search_model, run_query, set_chart, explain_last_query]
