# What each assistant can do

*Every chat in the portal is a model with a fixed set of tools. What it can do is exactly that
set: it cannot reach anything a tool does not offer, and every tool shows up in the transcript
when it is used.*

There are four places a model answers, and each is handed different tools:

| Where | Can | Cannot |
|---|---|---|
| **Chat** | Find members, run checked queries, chart them, run Python, build dashboards | Write SQL, edit the model, refresh a dashboard |
| **Model** assistant | Read the model, propose file changes, compile them | Write or deploy anything |
| An **Agent**'s chat | Write the Agent's files, check its queries, start a run | Run a Phase |
| A **Phase** of a run | What its `phase.yml` asks for | Anything it did not ask for |

None of them writes SQL, deploys the model, refreshes a dashboard or runs a Phase: those are
buttons a person presses.

## Chat

The question chat's model works on the chat's ref and has three toolsets.

**Asking the data**

| Tool | Does |
|---|---|
| `search_model` | Finds the measures and dimensions a question can reach, with their types, notes and the filter operators each allows. Called before any query |
| `run_query` | Runs a Cube query through the four checks of the [query gate](../architecture/query-gate.md), and returns rows and a result id, or the reason it was refused and what to fix. With `filter_from` it takes a filter's values from a column of an earlier result, which is how one question [spans two warehouses](chat.md#questions-across-two-warehouses) |
| `set_chart` | Replaces the chart drawn for the latest result. Rarely needed: one is chosen from the query's shape |
| `explain_last_query` | Shows the SQL Cube generated for the latest query |
| `load_grounding` | Reads one of the ref's [rules or skills](grounding.md) by name, when it fits the question |

**Python**

| Tool | Does |
|---|---|
| `export_result` | Writes a result's rows into the chat's sandbox workspace as a CSV |
| `run_python` | Runs a script in the sandbox and returns what it printed. Asks first while script approval is on, and any file it writes is offered as a download |

The sandbox has pandas, polars, duckdb, pyarrow, numpy, scipy, matplotlib and openpyxl, and
nothing can be installed. It holds no warehouse password and cannot query the warehouse: rows
reach it only through `export_result` or a file you upload. See
[Files and Python](chat.md#files-and-python).

**Dashboards**

| Tool | Does |
|---|---|
| `list_dashboards` | Lists the dashboards on this chat's ref, with their ids |
| `read_dashboard` | Shows one dashboard's tiles, their stored queries and charts, and its layout |
| `create_dashboard` | Makes an empty dashboard on this chat's ref |
| `add_tile` | Saves a query and its chart as a tile. The query is checked, not run |
| `update_tile` | Changes a tile's title, query or chart, re-checked like a new tile |
| `remove_tile` | Hides a tile. Reverting to a layout that named it brings it back |
| `set_layout` | Arranges the tiles in one to three columns, with how wide each is |
| `revert_layout` | Goes back to an earlier layout, as a new version, so a revert can itself be undone |

It sees only the dashboards on its own ref, and it cannot refresh one: a tile it adds has no data
until someone presses **Refresh**, because an assistant that could refresh would turn "tidy up
this board" into a dozen warehouse queries. A query answered with a lookup cannot become a tile,
because a tile is one query and would answer for every key. See [Dashboards](boards.md).

## The model assistant

The assistant beside the model editor (**Setup → Model**) works on the ref open in the editor,
and on its draft as you see it, including changes not yet deployed.

| Tool | Does |
|---|---|
| `list_model_files` | Lists the model's files on the ref |
| `read_model_file` | Reads one file as it stands in the draft, with any proposal made earlier in the turn |
| `propose_model_file` | Proposes a whole new version of one file: a cube, a view, or one of the ref's [grounding](grounding.md) files |
| `propose_delete` | Proposes deleting a file. Refused for a cube or its members |
| `validate_model` | Compiles everything proposed so far on a throwaway ref and reports what it would break, in the model and in saved queries |

It writes nothing. A proposal appears in the editor as a diff; you accept or reject each change,
and your own **Deploy** is what reaches Cube. It keeps no history: the conversation starts empty
on every visit. See [Change the model](editing-the-model.md#the-assistant).

## An Agent's chat

The chat on an Agent's **Build** tab writes the Agent's files and checks its prepared queries
against the model its runs will read. It can start a run from a brief, but the run waits at its
first Phase: each Phase is run, and each review point passed, from the **Run** tab. Its tools are
listed in [The agent chat](../agents/authoring-chat.md#what-it-can-do).

## A Phase of a run

Each Phase is one model turn, given only the tool Bundles its `phase.yml` asks for, plus
`write_output` and `load_grounding`. Its `query` Bundle is not the chat's: it writes rows to a file rather than into a
reply, and nobody is asked anything mid-step, so it cannot do a lookup. See
[Getting data into a Phase](../agents/data.md).

## Other AI tools

**Setup → Access** gives other AI tools, such as Claude, a read-only subset over MCP:
`search_model`, `describe_model`, `run_query` and `load_grounding`, through the same query gate. See
[Give tools to other agents](mcp.md).
