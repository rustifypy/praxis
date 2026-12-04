# Agent authoring

An **Agent** is an AI agent for data work you repeat — "every Monday, pull last week's sales,
compute the movers, write a digest for the regional managers". It runs as numbered **Phases**, one
after another: a model with the tools it asks for, or a fixed script. A person can read what each
Phase made before the next one starts.

This section is for whoever writes Agents. To *run* one, see [Run an Agent](../user-guide/running-agents.md).

## The ideas in one page

```mermaid
flowchart LR
    B[brief.md<br/>this run's request] --> P1
    C[_config/<br/>rules every run follows] -.reference.-> P1 & P2 & P3
    P1[01_pull<br/>model · query] -->|output/*.csv| P2[02_compute<br/>script]
    P2 -->|output/*.csv| G{{Gate:<br/>a person reads}}
    G --> P3[03_digest<br/>model, no tools]
    P3 -->|output/digest.md| D[done]
```

| Idea | What it means |
|---|---|
| **The folder is the Agent** | There is no database row and no builder. Editing the files is how an Agent changes, and an Agent can live in git. |
| **The number is the order** | `phases/01_pull` runs before `phases/02_compute`. Number them `01`, `02`, `03`, with no gaps. |
| **One Phase, one job** | A Phase that fetches does not also interpret. A bad plan is cheap to fix at a Gate and expensive to unpick from a finished report. |
| **Two kinds of Phase** | `kind: model` is one model turn with the tools it asks for. `kind: script` runs one Python file and calls no model. |
| **Two kinds of input** | A **reference** input is a rule from the Agent's folder, the same every run, and the model reads it word for word. A **working** input is material from *this* run: the brief or an earlier Phase's output. |
| **Data goes to files, not to the model** | A query writes every row to a CSV. The model sees only the file's *shape*: columns, row count, a few rows. |
| **Prepared work** | Queries and scripts are written once, when the Agent is written, and a run executes them as they are. |
| **Gates** | After a Phase with `review: required`, the run stops so a person can read — and edit — what it made. |
| **Fail loudly** | Anything that goes wrong fails the Phase and stops the run. A run never leaves a half-made file that looks finished. |

## Where to go next

- [Build on the canvas](canvas.md) — blocks, connectors, and adding, moving and deleting Phases.
- [Folder layout](layout.md) — every file and folder an Agent and a run have.
- [phase.yml reference](reference.md) — every field, with what it accepts.
- [Getting data into a Phase](data.md) — `extract`, shapes, and the sandbox.
- [Prepared work](prepared-work.md) — writing queries and scripts that run first time.
- [What fails a Phase](failures.md) — every check, and how to fix each one.
- [The agent chat](authoring-chat.md) — letting an agent write the Agent for you.
- [Example: weekly sales digest](example.md) — a complete three-Phase Agent, file by file.

The design follows *Interpretable Context Methodology* (arXiv:2603.16021). Why an Agent is files
and not rows is recorded in [decision 0006](../adr/0006-an-agent-keeps-its-state-in-its-folder.md).
