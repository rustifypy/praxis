import asyncio
from dataclasses import dataclass, field

from ..modelstore.catalog import Catalog
from ..modelstore.client import Bound
from ..modelstore.grounding import Grounding


@dataclass
class QueryRecord:
    query: dict
    sql: str | None
    row_count: int
    duration_ms: int | None
    warnings: list[str]
    # The header this result was rendered with, so `set_chart` is checked against the columns
    # that exist rather than the ones the model remembers.
    columns: list[dict] = field(default_factory=list)
    # Where the rows themselves are, since this record holds only their shape.
    result_id: str = ""
    # The earlier result whose values filtered this one, as `tool_end` recorded it. `query`
    # is then not the whole question, so no tile may be saved from it.
    lookup: dict = field(default_factory=dict)


@dataclass
class Session:
    catalog: Catalog
    client: Bound
    max_rows: int = 5_000
    executed: list[QueryRecord] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)
    chat_id: str = ""
    turn_id: str = ""
    cancel: asyncio.Event | None = None
    # Where a click answering a question arrives: run this script, or do these two columns
    # match. None means nothing can be asked: every script runs, and no lookup crosses
    # warehouses, since that needs a person to say the keys match.
    approvals: asyncio.Queue | None = None
    # Whether a script asks before it runs. Off once someone answers "always" in a chat, and
    # when `approve_scripts` is off — while a lookup across warehouses still asks.
    ask_scripts: bool = True
    # One question at a time: a model may ask for a script and a lookup in one step, and both
    # would wait on the one queue, where a click answers one and the other waits for ever.
    asking: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Column pairs across warehouses the user said match, as (earlier column, this member).
    # Rebuilt from the log, so a chat asks once per pair.
    matched: set[tuple[str, str]] = field(default_factory=set)
    # The sandbox workspace these files live in, when it is not the chat's. A Phase sets it to
    # its Run's, which is how a Run's files stay out of every chat's workspace — and why it is
    # separate from `chat_id`: a Phase wants the workspace *without* the `results` rows, since a
    # Run keeps nothing in the database.
    workspace: str = ""
    # Scripts reviewed when their Agent was written, text → filename. One sent to `run_python`
    # verbatim runs without asking; any other text asks. Empty everywhere but a Phase.
    prepared: dict[str, str] = field(default_factory=dict)
    # Every file a script wrote in this turn, by the path the sandbox reported. A Phase's
    # `write_output` reads it: a declared output a script already wrote is finished, and a model
    # re-typing it is a model that read the rows first.
    wrote: set[str] = field(default_factory=set)
    # What the ref says about reading its model, as it stood when the turn began: the
    # always-rules are in the prompt, the rest is read with `load_grounding`.
    grounding: Grounding = field(default_factory=lambda: Grounding({}))

    @property
    def workspace_key(self) -> str:
        """Which sandbox workspace to read and write. `scratch` is the shared one tests get: a
        Session with neither is not a chat and not a Run, and must not be handed the workspaces
        root itself."""
        return self.workspace or self.chat_id or "scratch"


def matched_pairs(events: list[dict]) -> set[tuple[str, str]]:
    """The cross-warehouse column pairs this chat's user confirmed, off each lookup's
    `tool_end`. An approval is never stored, so the confirmation lives on the step it allowed."""
    found: set[tuple[str, str]] = set()
    for event in events:
        data = event["data"]
        lookup = data.get("lookup") if event["type"] == "tool_end" else None
        if isinstance(lookup, dict) and lookup.get("confirmed"):
            found.add((str(lookup.get("column")), str(lookup.get("member"))))
    return found


def replay(events: list[dict]) -> tuple[list[QueryRecord], list[dict]]:
    executed: list[QueryRecord] = []
    rejected: list[dict] = []
    for event in events:
        data = event["data"]
        if event["type"] != "tool_end" or data.get("tool") != "run_query":
            continue
        if data.get("ok"):
            executed.append(
                QueryRecord(
                    query=data.get("query", {}),
                    sql=data.get("sql"),
                    row_count=data.get("rows_total", 0),
                    duration_ms=data.get("duration_ms"),
                    warnings=data.get("warnings", []),
                    # Absent on events written before results had a header, in which case
                    # `set_chart` rejects for want of columns rather than raising.
                    columns=data.get("columns", []),
                    result_id=data.get("result_id", ""),
                    lookup=data.get("lookup", {}),
                )
            )
        else:
            rejected.append({"query": data.get("query", {}), "errors": data.get("errors", [])})
    return executed, rejected
