# The Agent engine

`src/praxis/agents/`, tier 3. For what an Agent *is*, see [Agent authoring](../agents/index.md);
this page is how it runs.

| Module | Holds |
|---|---|
| `layout.py` | Every path an Agent has, and `writable` — the line between definition and record |
| `contract.py` | `AgentSpec`, `PhaseSpec`, `load` → `(Agent, Report)`. Every write-time check |
| `state.py` | `run.json`: `RunState`, `PhaseState`, `begin`, `mark_stale_after`, atomic `write` |
| `runner.py` | `begin`, `advance`, one Phase, the lock, collecting outputs |
| `prompt.py` | Everything a Phase's model sees |
| `tools.py` | Phase tools: `extract`, `extract_prepared`, `run_prepared`, `write_output` |
| `authoring.py`, `chat.py` | The agent chat: its tools and prompt |
| `events.py` | The run's `events.jsonl` sink |

## A run

An Agent names one ref, `ref:` in `agent.yml`, required — the ref every Run reads and every
prepared query is checked against. A Run records it in `run.json` when it begins (`state.begin`),
so no Phase reads another ref than the first. Both writers of `agent.yml`, the agent chat and the
file route, write through `agents/definition.py`, which refuses a changed `ref:`
(`revise.moved_ref`) unless the store says the ref was deleted (`ModelStore.gone`), the same rule
as choosing another on the Agent's page.

```mermaid
stateDiagram-v2
    [*] --> paused: begin (at Phase 1)
    paused --> running: advance
    running --> paused: Phase done, review required, a Phase follows
    running --> running: Phase done, review none
    running --> done: last Phase done
    running --> failed: Phase failed
    failed --> paused: Re-run from here
    done --> paused: Re-run from here
```

`advance` is the only entry point a route needs. It holds the Agent's lock (`run.lock`,
`core.filelock.try_lock` — deliberately not `core.jobs`, whose lock is machine-wide) and runs
Phases until a Gate, a failure, the end, or a cancel. A Phase with `review: none` is run
*through*, and so is the last Phase whatever its `review:` says — there is nothing after it to hold
back.

One Phase:

1. Mark it `running`, and the run `running`.
2. **Gather**: read prepared queries and scripts, read Reference inputs (clipped at 20,000
   characters), and upload every Working input to the run's sandbox workspace
   (`agent-<agent>-<run>`), deleting a same-named file first — the sandbox renames on collision,
   and the edit made at a Gate must be the file the next Phase reads. Tabular inputs become
   profiles for the prompt.
3. Snapshot the workspace listing, so only this Phase's new files are collected.
4. Execute: one `run_turn`
   with `ModelCallLimitMiddleware(20, exit_behavior="error")` and a `run_python` limit of 8.
5. **Collect**: new sandbox files go to `output/` if declared, `scratch/` otherwise. A file from
   the sandbox wins over one `write_output` wrote.
6. Check every declared output exists, and no declared `.csv`/`.tsv` outside `may_be_empty` is
   header-only.
7. Mark later `done` Phases `stale`, and write `run.json` atomically.

**Everything that goes wrong fails the Phase**, which is why a Phase does not run under the
chat's `exit_behavior="end"`: an unattended run that writes a confident artifact from half the
work is worse than one that stops. A cancelled stream (closed tab, restart) is caught as
`BaseException`, recorded as *the phase stopped before it finished*, and re-raised.

## Two kinds of pause

| | Gate | Approval |
|---|---|---|
| Where | between Phases | inside a Phase |
| Recorded | `run.json` (`waiting: "gate"`) | an in-memory queue |
| Survives restart | yes | no — the Phase fails |

## Prepared work and approvals

`build_phase_tools` sets `session.prepared = {text: name}` from the Phase's scripts. `run_python`
skips approval when the script text matches exactly. `session.wrote` records files any script
wrote, and `write_output` refuses those names and names `extract` wrote — a model can never
replace data with a transcription.

## Editing from the canvas

The canvas is a view of the folder and stores nothing
([why](#the-canvas-stores-nothing)). `api/agents/canvas.graph`
draws it from `contract.load` and ships every rule the browser would otherwise guess: `feeds`
(which blocks a Phase may connect to, asked of `contract.may_read`), `problem` on each input
(asked of `contract.working_problem`, the same check `load` refuses with), and `held` (why the
order cannot change now).

```mermaid
flowchart LR
    C["Agent chat<br/>write_agent_file · delete_agent_file"] --> W["definition.py<br/>every refusal, once"] --> F[("agents/&lt;name&gt;/<br/>the folder")]
    E["Files tab<br/>hand edits"] --> W
    D["Canvas gestures<br/>draw a connector · drag a block · +"] --> R["revise.py"] --> W
    D --> S["structure.py"] --> F
    F --> L["contract.load"] --> G["canvas.graph"] --> V["Canvas and block card<br/>(read-only)"]
```

Everything that changes an Agent changes its files, and everything shown is read back from them.
The block card edits nothing except which files a drawn connector carries. Settings, outputs, the
brief, References and deleting a Phase go through the agent chat, which writes whole files and is
told after each write whether the Agent still runs. Two modules make the canvas's own changes:

| Module | Changes | Refuses |
|---|---|---|
| `agents/revise.py` | a drawn connector: inputs appended to one `phase.yml`, round-trip with `ruamel.yaml` so comments survive | a backward or undeclared connection; a file `PhaseSpec` refuses |
| `agents/structure.py` | the order: insert and move — renaming folders and rewriting every text file that names one | a move that puts a reader before what it reads; any change while a run is running or paused |

`structure.propose` is what the confirm sheet shows; `structure.apply` proposes again under the
runner's lock and applies exactly that. A paused run blocks it because `state.begin` fixed the
run's Phase list by folder name and `runner.advance` finds the next Phase by it.

## Why it is built this way

### The folder is the state

Every other stateful thing in the portal is a row. An **Agent** is not: its definition, its
**Runs**, each Run's event log and artifacts, and where a Run is paused are plain files under
`agents/` in the directory `praxis` was launched from, or `AGENTS_DIR`. `core.db.metadata`
declares none of it.

The design follows *Interpretable Context Methodology* (arXiv:2603.16021): for sequential,
human-reviewed work the filesystem does what a framework would do in code. Folder numbering is
the execution order, one Phase's `output/` is the next Phase's input, and a Run's state is what is
on disk. A row would be a second source of truth that can disagree with the files, and it would
take away what the files are for — copy an Agent to hand it over, `ls` a Run to see what it made,
`git diff` a prompt to see what changed about the pipeline. Not `DATA_DIR`: an Agent beside the
code is an Agent in git.

Three things follow. `run_turn` takes its sink, so a Run writes its own `events.jsonl` through the
same loop a chat uses. A Phase's query writes a CSV into `output/` (`extract`) rather than a
`results` row, because that file *is* the handoff. And the agent chat's binding is
`agents/<agent>/chat.json`, part of the Agent's state like everything else about it.

What is given up: a Run is only as durable as its files. An **approval** waits on an in-memory
queue inside a Phase and cannot be written down, so a restart while a script waits fails that
Phase. A **Gate**, between Phases, survives anything.

### No tool starts a Run

There is no `run_agent` in `llm_turn/tools/`. Running a Phase *is* `run_turn`, so the runner sits
above `llm_turn/`, and a tool that started a Run would import upward — what `test_layering`
refuses. Handing the runner to the tool as a callback would pass the static check and hide the
cycle from it, which is worse. A Run starts from the Agents page or from the agent chat, which is
built one tier up and is where someone is already talking about the Agent.

### The canvas stores nothing

Every position is computed from the folder each time it is drawn; nothing about the canvas is
saved. A stored position would be a second statement of the order the folder numbers already
give, and the first time a block moved without a rename, the picture and the Run would disagree.
So the canvas only asks: a drag asks `agents/structure.py` to renumber folders (after a confirm
sheet built by the same function that applies it), a connector asks `agents/revise.py` to edit
`inputs:`, and the order is refused while a Run is going or paused, because `state.begin` fixed
that Run's Phase list by folder name. What is given up: free arrangement, parallel branches and
notes pinned to a block — the first two would draw an Agent that runs differently, and notes
belong in `CONTEXT.md`, where the model reads them too.

### Every Phase is a model turn

There is one kind of Phase: one `run_turn` on its `CONTEXT.md`. Fixed work is a **prepared
script** under `scripts:` that the prose tells the model to run with `run_prepared`. A second,
model-free "script Phase" would overlap with a prepared script that already runs unchanged without
approval, could not adapt when a brief asks for a different cut, and would give the runner a second
path and failure mode. What is given up: pure computation still costs one model call, and its
determinism rests on the prose and on `Session.prepared` matching the script's whole text. Any
departure from the prepared script is flagged on the Run page and asks for approval.

## Tests

The deterministic half is covered: contract parsing and each refusal, path-root resolution,
which checks belong to write time versus run time, `run.json` transitions including Stale,
`layout.writable`, which artifact a Gate permits, the canvas's graph, and every `revise` and
`structure` change and refusal. A real run needs both services and a model,
so it is verified by running one.
