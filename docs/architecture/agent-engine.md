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
([decision 0008](../adr/0008-the-canvas-is-a-view-of-the-folder.md)). `api/agents/canvas.graph`
draws it from `contract.load` and ships every rule the browser would otherwise guess: `feeds`
(which blocks a Phase may connect to, asked of `contract.may_read`), `problem` on each input
(asked of `contract.working_problem`, the same check `load` refuses with), and `held` (why the
order cannot change now).

```mermaid
flowchart LR
    C["Agent chat<br/>write_agent_file · delete_agent_file"] --> F[("agents/&lt;name&gt;/<br/>the folder")]
    D["Canvas gestures<br/>draw a connector · drag a block · +"] --> R["revise.py · structure.py"] --> F
    E["Files tab<br/>hand edits"] --> F
    F --> L["contract.load"] --> G["canvas.graph"] --> V["Canvas and block panel<br/>(read-only)"]
```

Everything that changes an Agent changes its files, and everything shown is read back from them.
The block panel edits nothing except which files a drawn connector carries. Settings, outputs, the
brief, References and deleting a Phase go through the agent chat, which writes whole files and is
told after each write whether the Agent still runs. Two modules make the canvas's own changes:

| Module | Changes | Refuses |
|---|---|---|
| `agents/revise.py` | a drawn connector: inputs appended to one `phase.yml`, round-trip with `ruamel.yaml` so comments survive | a backward or undeclared connection; a file `PhaseSpec` refuses |
| `agents/structure.py` | the order: insert and move — renaming folders and rewriting every text file that names one | a move that puts a reader before what it reads; any change while a run is running or paused |

`structure.propose` is what the confirm sheet shows; `structure.apply` proposes again under the
runner's lock and applies exactly that. A paused run blocks it because `state.begin` fixed the
run's Phase list by folder name and `runner.advance` finds the next Phase by it.

## Tests

The deterministic half is covered: contract parsing and each refusal, path-root resolution,
which checks belong to write time versus run time, `run.json` transitions including Stale,
`layout.writable`, which artifact a Gate permits, the canvas's graph, and every `revise` and
`structure` change and refusal. A real run needs both services and a model,
so it is verified by running one.
