# The agent chat

You do not have to write an Agent by hand. Open **Agents**, click an Agent's card or **New agent**, and the chat
is docked beside the canvas on the **Build** tab (**Show the chat**, at the end of the
**Canvas**/**Files** bar, if it is folded). It is its own agent — separate from the question-answering chat — and its
only job is writing the Agent's folder. It does not run the analysis itself.

It keeps no history: it starts empty each time the Agent is opened, and **New chat** (the **+**
at its top, once something has been said) starts over. What it wrote is in the files, which is
what the next conversation reads.

It works on the Agent's ref — the `ref:` in its `agent.yml` — so `search_model` and `check_query`
read the model a run of this Agent will read.

## What to tell it

Describe the *work*, not the files:

> Pull today's stock and the last 4 weeks of sales. Forecast demand. Then plan transfers from
> stores with too much stock to stores with too little. I want to review the forecast before
> transfers are planned.

It will ask what comes in, what has to come out, and where you want to check. It should not
invent a five-Phase pipeline for a question that needs two.

## What it can do

| Tool | What it does |
|---|---|
| `list_agents` | Every Agent under the root |
| `create_agent` | Make a new Agent folder with `agent.yml`, `CONTEXT.md`, `_config/` and an empty `phases/`, on the chat's ref, and point the chat at it. The name is lower case letters, digits and hyphens |
| `list_agent_files`, `read_agent_file` | Look before changing anything |
| `write_agent_file`, `delete_agent_file` | Write or delete one whole file. After every change it is told whether the Agent still passes the checks. A write to `agent.yml` that changes `ref:` is refused while that ref exists, and `agent.yml` is never deleted |
| `search_model` | Find measures and dimensions in the served model — reads the model, never data |
| `check_query` | Check a Cube query exactly as a run will, without running it, and return the CSV header `extract` will write |
| `validate_agent` | Every write-time check, plus every prepared query compiled against the model |
| `start_run` | Start a run from a brief and return its id. The run happens on the Run tab, not in the chat |
| `read_run_state` | Where the most recent run got to, and which Phases are stale |

It writes only the paths listed in [What can be written](layout.md#what-can-be-written-as-part-of-the-definition).

## What it is told

The agent chat's instructions cover: consecutive numbering; `may_be_empty`; bundles and asking for
the least; prepared queries first, checked, then scripts from their headers; giving Phases with
prepared work the brief; no relative `dateRange`; and `validate_agent` before calling an Agent
ready. It ends by telling you that scripts are checked only when a run executes them — the first
run of a new Agent is its test.

## Editing by hand

Every file is also editable under **Files** on the Build tab: the Agent's own files under
**Agent**, `_config/` under **Reference**, then one group per Phase. **Save** (or Ctrl-S) writes
the open file. On the [canvas](canvas.md) itself, drawing a connector adds an input to
`phase.yml`; anything else is asked of this chat or edited under **Files**. Saves are checked the
same way, and a save that changes `ref:` in `agent.yml` is refused while that ref exists. Because the folder is the Agent, you can equally edit it in your own editor and commit
it to git. Note that the repository's `.gitignore` ignores `/agents/*`, so keep Agents you want
versioned in their own repository, or point `AGENTS_DIR` at one.

The question-answering chat **cannot** start a run; see
[the Agent engine](../architecture/agent-engine.md#no-tool-starts-a-run).
