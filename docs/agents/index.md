# Agent authoring

An **Agent** is an AI agent for data work you repeat — "every Monday, pull last week's sales,
compute the movers, write a digest for the regional managers". It runs as numbered **Phases**, one
after another. Each Phase is one model turn on its own instructions, with the tools it asks for;
work that never changes is a prepared script it runs as written. A person can read what each Phase
made before the next one starts.

This section is for whoever writes Agents. To *run* one, see [Run an Agent](../user-guide/running-agents.md).

## How you make one

```mermaid
flowchart LR
    A["Describe the work<br/>in the agent chat"] --> B["Shape it<br/>on the canvas"]
    B --> C["Run it<br/>with a brief"]
    C --> D["Read what<br/>each phase made"]
    D -. change something .-> B
```

1. **Agents** on the rail opens a card for each Agent. **New agent** asks for a title and a ref, then makes one, and its card opens
   it over the full width; **←** goes back to the cards.
2. On the **Build** tab, the [agent chat](authoring-chat.md) writes the folder for you from a
   description of the work: phases, instructions, and queries checked against your data model.
3. The [canvas](canvas.md) draws it, one block per Phase, each listing its Inputs, Outputs,
   Guidance and Prepared work.
   Drag a connector to hand a file from one Phase to a later one, drag a block to move it, and
   click one to read it in full in the panel. Anything else, ask for in the chat.
4. The **Run** tab starts a run from a brief and shows it on the same canvas, or as a story to
   read Phase by Phase. See [Run an Agent](../user-guide/running-agents.md).

<figure markdown>
![The Agents page: a card per Agent, the Build canvas, a block opened in the panel, and the agent chat beside it](../assets/agents/build.gif)
<figcaption>The <b>Build</b> tab. Only Phases are blocks. Each says what its model is told to do, then what passes between Phases in a run (<b>Inputs</b> and <b>Outputs</b>) and what the block itself is given (<b>Guidance</b> and <b>Prepared</b> work). The panel shows a block and does not edit it; <b>Chat</b> beside it is where you ask for changes.</figcaption>
</figure>
<div class="ui-label">Inputs</div>
<div class="ui-faint">2 files from 01</div>
<div class="ui-label">Outputs</div>
<div class="ui-faint">4 files, read by 03</div>
<div class="ui-label">Guidance</div>
<div class="ui-faint">brief.md</div>
<div class="ui-label">Prepared</div>
<div class="ui-file"><span>compute_wow.py</span></div>
<div class="ui-label">Settings</div>
<div class="ui-faint">Review — runs straight on<br/>Tools — <b>python</b></div>
<div class="ui-label">Files</div>
<div class="ui-faint">phase.yml · CONTEXT.md</div>
</div>
</div>
</div>
</div>
</div>
<p class="ui-caption">The <b>Build</b> tab. Only Phases are blocks. Each says what its model is told to do, then what passes between Phases in a run — <b>Inputs</b> and <b>Outputs</b> — and what the block itself is given — <b>Guidance</b> (the brief and the Agent's own References) and <b>Prepared</b> work — each in a section of its own, and at the foot its folder and the tools it may use. The selected block is open in the panel, which shows it and does not edit it; <b>Chat</b> beside it is where you ask for changes.</p>

## The ideas in one page

| Idea | What it means |
|---|---|
| **The folder is the Agent** | The canvas and the chat both edit files in `agents/<name>/`, and nothing else. An Agent can live in git, and editing the files by hand works too. |
| **The number is the order** | `phases/01_pull` runs before `phases/02_compute`. Number them `01`, `02`, `03`. A gap is accepted, but then a folder's number no longer says its position. |
| **One Phase, one job** | A Phase that fetches does not also interpret. A bad plan is cheap to fix at a Gate and expensive to unpick from a finished report. |
| **Every Phase is one model turn** | The model follows the Phase's `CONTEXT.md` with the tools it asks for. Work that never changes is a prepared script it runs as written. |
| **Two kinds of input** | A **reference** input is a rule from the Agent's folder, the same every run, and the model reads it word for word. A **working** input is material from *this* run: the brief or an earlier Phase's output. On the canvas a block lists earlier Phases' files as **Inputs**, and the brief with its References as **Guidance**. |
| **Data goes to files, not to the model** | A query writes every row to a CSV. The model sees only the file's *shape*: columns, row count, a few rows. |
| **Prepared work** | Queries and scripts are written once, when the Agent is written, and a run executes them as they are. |
| **Gates** | After a Phase with `review: required`, the run stops so a person can read — and edit — what it made. |
| **Fail loudly** | Anything that goes wrong fails the Phase and stops the run. A run never leaves a half-made file that looks finished. |

## Where to go next

- [Build on the canvas](canvas.md) — blocks, connectors, and adding and moving Phases.
- [The agent chat](authoring-chat.md) — letting an agent write the Agent for you.
- [Folder layout](layout.md) — every file and folder an Agent and a run have.
- [phase.yml reference](reference.md) — every field, with what it accepts.
- [Getting data into a Phase](data.md) — `extract`, shapes, and the sandbox.
- [Prepared work](prepared-work.md) — writing queries and scripts that run first time.
- [What fails a Phase](failures.md) — every check, and how to fix each one.
- [Example: weekly sales digest](example.md) — a complete three-Phase Agent, file by file.

The design follows *Interpretable Context Methodology* (arXiv:2603.16021). Why an Agent is files
and not rows is recorded in [the Agent engine](../architecture/agent-engine.md#the-folder-is-the-state).
