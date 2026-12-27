# Praxis

The portal answers questions about a deployment's warehouses through a semantic layer it does
not run. Everything it queries, or stores a model in, sits behind an address someone else started.

This is the glossary. Implementation guidance lives in `AGENTS.md`; nothing here should describe
how anything works.

<!-- The docs site's glossary page includes everything from here on. --8<-- [start:terms] -->

## Language

### What a deployment is

**Deployment**:
The addresses that serve the model and the secrets they share, together with every **Warehouse**
the model reads. There is exactly one.
_Avoid_: source, connection, environment, instance

**Warehouse**:
One database the model reads, with its settings. A deployment holds up to eight. Its cubes are
Cube's data source of the same name.
_Avoid_: source, data source, connection, database — "data source" is Cube's word for what a
warehouse is declared as, and the other three read as the whole deployment

**Key**:
A warehouse's short, permanent name: a lowercase letter and up to nine more letters or digits.
It is the folder its model lives in (`cubes/<key>/`, `views/<key>/`), the start of every cube and
view name (`<key>_orders`), and the data source those cubes declare. Fixed once stored, because
every saved query names it.
_Avoid_: id, slug, name — the **Label** is the name a person reads

**Label**:
What a warehouse or a ref is called on screen. Free to change; nothing refers to it.
_Avoid_: title, display name

**Pending**:
A warehouse whose settings changed after the running deployment last proved it could query it.
Settled by a check that passes; the fix is to run the semantic hand-over again.
_Avoid_: unapplied, dirty, out of date

**Semantic deployment**:
The model store and the Cube behind it, reached at a single address. Cube has no address of its
own.
_Avoid_: Cube, the cube service, the semantic service

**Store**:
The model store: owner of the data model's files, every ref of them, and the only door to Cube.
It keeps no history: a ref holds its current model and nothing earlier.
_Avoid_: repo, model service, registry

The word points at two sizes of thing, and both are correct. **A Store** is the service — one of
three containers in a **Semantic deployment**, the one holding the model. **`modelstore`** is what
this side calls everything reached through it: the client, the served model, and the generating and
editing of it. So the deployment is addressed as `semantic` (the wire key, the compose file, the
`GET /api/onboarding/deployment/semantic/compose` route) while the package is `modelstore`.
Neither name is wrong; expecting one word to mean one size of thing is.

**Sandbox**:
Where the agent runs Python. Optional to the code, required by onboarding.
_Avoid_: runner, executor, scratch

**Contract**:
The integer a deployment and the portal must agree on to speak to each other.
_Avoid_: version — it says whether two builds are compatible, not which build either is

### Conditions of a deployment

Four separate questions. Conflating them is the mistake this vocabulary exists to prevent.

**Deployed**:
An address has been stored. Says nothing about whether anything answers there.
_Avoid_: running, started, stopped, connected — the portal starts nothing, so it can never
observe a stop

**Onboarded**:
Setup finished: both addresses stored **and** a model in the store. A different question from
**Deployed**, because neither the sandbox address nor the model is part of that one. Setup's last
step is what builds the model, so two answering addresses and an empty store is the state setup is
*entered* in.
_Avoid_: configured, ready, complete

**Reachable**:
The address answers, and what answers is the thing we think it is — the right kind of service, a
matching **Contract**, and a token it accepts. Asked about an address someone just pasted.
_Avoid_: healthy, up, alive — each is vague enough to absorb the other three conditions

**Serving**:
What Cube is compiling and exposing right now. The truth about the model, as against what the
portal last did to it.
_Avoid_: built, compiled, live, deployed

### The model

**Ref**:
A named, whole copy of the data model, compiled and served independently of every other. Refs
are peers: none is made from another after it is created, none is merged into another, and the
store keeps no history of one — only its current **Rev**. `main` is a ref like any other, edited
and deployed the same way; it is the one that cannot be deleted.
_Avoid_: branch, edition — both imply a ref descends from another and returns to it; version —
that is a **Rev**

**Rev**:
A **Ref**'s revision number, which moves on every **Deploy** that changes something. What a
**Draft** was opened at, and so what makes a deploy over someone else's a refusal rather than a
silent overwrite.
_Avoid_: sha, commit — a rev counts deploys; it is not a content hash

**Default ref**:
The **Ref** a new chat, dashboard or Agent starts on, written into it by name when it is made, and
what an MCP connection or a model build uses when it names none. A pointer on the deployment
row; moving it moves nothing already made. `main` when it is unset or names a ref the store no
longer has.
_Avoid_: main — main is a ref, and the default may be another; production, live

**Throwaway ref**:
A `check-…` or `probe-…` **Ref** praxis makes underneath something else and sweeps: a Deploy
compiles a draft on a `check-` ref before storing it, and `read` probes the warehouse on a
`probe-` one. Never listed, never named by a person, and every route but the rejected-build view answers 404 for one. A
build Cube refuses keeps its `check-` ref so the rejected model can be read.
_Avoid_: candidate, preview — each names only one of its two uses

**Draft**:
A **Ref**'s model files on this machine while they are being edited, beside a copy of what the
store had at the **Rev** they were opened from — its **Origin**. A draft holds no history, and it
is a working copy, never a second source of truth.
_Avoid_: workspace, working tree, checkout, clone — each implies version control, which neither
side has

**Origin**:
What the store held for a **Draft**'s **Ref** at the **Rev** it was opened from. What makes an
edit reversible and staleness a comparison rather than a guess.
_Avoid_: base, head, remote — each implies version control

**Deploy**:
Storing a **Draft** as its **Ref**'s next **Rev**, whole: compiled on a **Throwaway ref** first,
checked against saved queries, then written in one request, and served from the next query. The
only way a ref changes. **Validate** is the same check without the write.
_Avoid_: save — saving (Ctrl-S) writes typed text into the **Draft** on this machine and serves
nothing; publish, commit, merge, push — each names a version-control step, and a deploy is none
of them. Not **Deployed**, which is about an address, not a model

**Unsaved**:
Text typed into the editor and not yet written to the **Draft**. It exists in one tab and nowhere
else; a reload discards it, and nothing else does.
_Avoid_: staged — it implies a checked set held between the editor and the **Draft**, and there is
none

**Proposal**:
A model file the editor agent wants written, waiting for a person to accept it. It is on no
**Ref** — the agent deploys nothing.
_Avoid_: edit, change — both imply it has happened

**Grounding**:
What a **Ref** tells every agent answering questions about it, beside its model under
`grounding/` and never compiled: **Rules**, **Skills** and **Certified queries**. Deployed with
the ref, whole, and in force from the next turn. It warns and never refuses: no grounding file
stops a **Deploy**.
_Avoid_: guidance — that is a **Phase**'s; context, knowledge, instructions, prompt

**Rule**:
A statement about reading the data that holds across members, cubes or warehouses. `always`
puts it in every prompt; `agent_requested` lists it by its description, read when it fits. A
note about one member is that member's `ai_context`, not a rule.
_Avoid_: policy, guideline; a **Gate** — that is a pause between Phases

**Skill**:
How to answer a kind of question, listed by when it applies and read when it fits.
_Avoid_: playbook, recipe, tool — a tool is something an agent calls

**Certified query**:
A Cube query someone checked, with the phrasings it answers, offered beside `search_model`'s
answer when a question matches. A model that can no longer answer it is a warning at
**Validate** and **Deploy**.
_Avoid_: saved query — that is a dashboard tile's; template, example

**Cube**:
The engine that compiles the model, turns a query into SQL for one **Warehouse**, and runs it.
It sits behind the **Store** and has no address of its own. A **cube** in lower case is one file of
the model: the measures, dimensions and joins over one table.
_Avoid_: semantic layer for Cube alone — that is the whole **Semantic deployment**; table for a cube

**View**:
A file of the model that exposes chosen members of one or more cubes under one name, which is
what a question is asked against. Views may be rewritten freely; cubes only grow.
_Avoid_: dataset, report

**Catalog**:
The model as Cube serves it on one **Ref**: every member a query may name, with its type and
description. Read from Cube, never from the files.
_Avoid_: schema — that is the shape of a query; for a warehouse's tables, **Introspection**

**Introspection**:
What a **Warehouse**'s tables and columns looked like when they were last read, kept on its row.
What a **Build** starts from and what **Drift** is measured against.
_Avoid_: catalog, metadata, schema

**Build**:
Making a warehouse's model from its tables, in four stages that each run on their own: `read`,
`cubes`, `describe`, `views`. A build writes to one **Ref**, through the same check a **Deploy**
uses.
_Avoid_: generate, sync, connect — connecting is a form, and a build is what runs after it

**Drift**:
The difference between a **Ref**'s cubes and the warehouse's tables as last read: tables and
columns that are new, and ones that are gone. What is new can be added to the **Draft**; what is
gone is only reported.
_Avoid_: migration, sync, diff — nothing is applied by noticing it

### Asking

**Chat**:
A conversation with the model about the data, on one **Ref**. The question chat keeps a history;
the model editor's and an Agent's chats start empty on every visit.
_Avoid_: session, thread — both are names for how it is stored, not what it is

**Query gate**:
The four checks every query passes before it runs: its shape, its members and operators, Cube
compiling it, and running it under row and time limits. A refusal is an answer, saying what to fix.
_Avoid_: gate on its own — that is the **Gate** in an **Agent**; validation, guardrail

**Result**:
The rows one query returned in a chat, stored with it and addressed by its own id.
_Avoid_: output — that is what a **Phase** writes; dataset, table

**Lookup**:
A query that takes a filter's values from a column of an earlier **Result**, which is how one
question spans two warehouses. Across warehouses the person is asked whether the two columns are
the same key, once per pair in a chat.
_Avoid_: join — Cube cannot join across warehouses, and a lookup is not one

**Approval**:
The yes or no a person gives before a script runs in the **Sandbox**, mid-step. It is held in
memory only, so a restart while one waits ends that step.
_Avoid_: **Gate** — that is the pause between Phases, recorded on disk; review, confirm

### Dashboards

**Dashboard**:
A saved page of **Tiles** on one **Ref**. The rail calls them Boards.
_Avoid_: report, page

**Tile**:
One stored query and its chart on a **Dashboard**. It stores the query, never the rows.
_Avoid_: widget, card, panel

**Refresh**:
Running every tile of a **Dashboard** again, all compiled before any runs. A button a person
presses; the model cannot.
_Avoid_: reload, sync, update — a refresh never changes a tile's query

**Layout**:
The order, width and columns of a dashboard's tiles. Every change is a new version, so any
earlier one can be returned to.
_Avoid_: grid, arrangement

### Access

**Access**:
Letting another AI tool call praxis's read-only query tools over MCP, one connection per **Ref**.
_Avoid_: integration, API — the HTTP API is a separate thing

**Token**:
The secret a client of **Access** holds. It names its **Ref**, so it can never read another;
rotating it is how access is taken back.
_Avoid_: key, password

**Setup**:
The screens for connecting and shaping the data — Warehouses, Model, Access and Deployment — set
apart from the daily work of Chat, Boards and Agents.
_Avoid_: settings, admin

### Agents

An AI agent for work someone repeats: a sequential pipeline, defined by a folder rather than by
code. The words here
are deliberately not the words the model side already uses: almost every obvious one is taken,
and reusing it would name two different things.

**Agent**:
The folder defining one AI agent's pipeline: its numbered **Phases**, the prose instructing each, and the
reference material they share. The folder *is* the definition — nothing else describes an Agent,
and editing the files is how an Agent is changed. Those files are written in one place,
`agents/definition`, whoever writes them: the agent chat or a person in **Files**.
_Avoid_: pipeline — that is the model build (`/api/onboarding/pipeline`); workspace — that is a
**Draft**'s tree; workflow

"The agent" also means the model answering in a chat — the question chat's, the model
editor's, or the one that authors an Agent — and its code is `praxis.llm_turn`. Where the two
could be confused, write **Agent** for the folder and "the model" for the one in a chat. Every
**Phase** is one model turn, and it is called a Phase, so that an Agent is not made of agents.

`agents/` names two sizes of thing, and both are correct — the same way **Store** does. `agents/`
in the launch directory is the *content*: the Agent folders someone authors, edits and commits.
`praxis.agents` is the *engine* that reads them. Neither name is wrong; expecting one word
to mean one size of thing is.

**Phase**:
One step of an **Agent**, and one numbered folder in it: one model turn with a scoped prompt and
toolset. Work that never changes is a prepared script the turn runs as written; there is no
second kind of Phase.
_Avoid_: stage — `modelgen` has four and `workspace.stage` is a function; step — those are
`modelgen`'s step rows; node, task

**Run**:
One execution of an **Agent**, and one folder under it holding everything that execution produced.
A Run outlives the request that started it: it pauses at a **Gate** and is resumed later.
_Avoid_: job — `core.jobs` is a different mechanism holding a machine-wide lock, and a Run must
never take it; execution, invocation

**Gate**:
The pause after a **Phase** where a person reads what landed and edits it before the next Phase
reads it. Required unless that Phase says otherwise. This is what an **Agent** is for.
_Avoid_: approval — that is the separate yes/no a script asks before it runs, and the two pause a
**Run** in structurally different places; checkpoint, breakpoint

**Brief**:
The free text a **Run** is started from, written into the Run's folder as its first **Working**
input. What varies between two Runs of one **Agent**; everything else about them is identical.
_Avoid_: prompt, question — a **Phase**'s prose is neither; parameters, which implies a form

**Reference**:
A **Phase** input belonging to the **Agent** and stable across every **Run** — voice, conventions,
domain rules. Resolves against the Agent's folder, and reaches the model inlined verbatim, because
it is meant to be read as a constraint.
_Avoid_: config, static, context

**Working**:
A **Phase** input this **Run** produced — an earlier Phase's output, or the **Brief**. Resolves
against the Run's folder, and reaches the model as text or as a shape, because it is meant to be
read as material.
_Avoid_: artifact on its own — both kinds are files; intermediate, temp

**Guidance**:
What a **Phase** reads to steer its work rather than to work on: the **Brief**, if it reads it, and
its **Reference** files. A grouping on the **Canvas**, not a third kind of input — the Brief is
still **Working** and a Reference still a Reference; what they share is that the Phase is given
them directly, never handed them by an earlier Phase.
_Avoid_: References for the group — the Brief is not one; context, config

**Bundle**:
A named set of tools a **Phase** may ask for. The menu is closed, so a tool can be renamed
without breaking a file somebody wrote.
_Avoid_: toolset, scope, permissions

**Stale**:
A **Phase** whose output on disk came from an input that has since changed — an earlier Phase was
re-run, or a person edited what it read. The output is still there and still readable; what is
gone is the claim that it follows from what is above it.
_Avoid_: dirty, invalid, outdated — the first two say it is wrong, and it is not

**Canvas**:
An **Agent** drawn from its folder: a **block** per **Phase**, and a **connector** per file one
Phase hands a later one. A block lists those files under Inputs, and its **Guidance** under its own
heading. A view, never a store — a block's place
is its folder number, and every change made on it is a change to the files. The same canvas, read-only, shows one **Run**.
_Avoid_: node, edge, graph in anything a person reads; workflow, which names a builder of a kind an
Agent deliberately is not

**Extract**:
A **Phase**'s query: its rows go straight to a CSV in the Phase's output, never into the model's
reply. The model sees the file's **Profile**.
_Avoid_: export — that copies a chat's **Result** into the sandbox; download

**Profile**:
What the model is told about a file instead of its rows: its size, its row count, each column's
type, distinct values, nulls and range, and the first few rows.
_Avoid_: summary, preview, schema

**Prepared work**:
Queries and scripts saved with a **Phase**, which a **Run** runs as written instead of working them
out again. An unchanged prepared script runs without an **Approval**.
_Avoid_: template, macro, cached

<!-- --8<-- [end:terms] -->
