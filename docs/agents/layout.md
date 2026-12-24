# Folder layout

## Where Agents live

Agents live in an `agents/` folder **in the directory you start `praxis` from**. Set `AGENTS_DIR` to
an absolute path to put them somewhere fixed. A folder under that root is an Agent when it holds an
`agent.yml`; anything else there is ignored.

An Agent's folder name is its identity. It must match `^[a-z0-9][a-z0-9-]*$` — lower case, digits
and hyphens — because it appears in URLs and in `ls`.

## The definition

```
agents/sales-digest/
  agent.yml                title, description and ref
  CONTEXT.md               what this Agent is for, and how its Phases fit
  _config/                 reference material every run shares
    voice.md
  phases/
    01_pull/
      phase.yml            the contract: review, tools, inputs, outputs, prepared work
      CONTEXT.md           the instructions this Phase's model follows
      queries/             prepared Cube queries, one <name>.json each
        sales_by_store_daily.json
      references/          reference material only this Phase needs
    02_compute/
      phase.yml
      compute_wow.py       a prepared script
    03_digest/
      phase.yml
      CONTEXT.md
```

| Path | Required | Read by |
|---|---|---|
| `agent.yml` | yes | the portal — see [agent.yml](reference.md#agentyml) |
| `CONTEXT.md` | recommended (a warning if empty) | every Phase's model, as "what this pipeline is for" |
| `_config/**` | no | a Phase that names a file there as a `reference:` input |
| `phases/NN_name/phase.yml` | yes | the portal — see [phase.yml](reference.md#phaseyml) |
| `phases/NN_name/CONTEXT.md` | yes | that Phase's model, as its instructions |
| `phases/NN_name/*.py` | for prepared scripts | the sandbox |
| `phases/NN_name/queries/<name>.json` | for prepared queries | `extract_prepared` |
| `phases/NN_name/references/**` | no | a Phase that names it as a `reference:` input |

### Phase folder names

A Phase folder is named `NN_name`: two or more digits, an underscore, then lower-case letters,
digits and underscores (`^(\d{2,})_([a-z0-9][a-z0-9_]*)$`). A folder under `phases/` that does
not match is not a Phase and is skipped, so you can keep notes beside your Phases.

**The number is the execution order**, and it is read as a number, not as text:

- Number Phases `01`, `02`, `03`, so a folder's name is its position. A gap is accepted, but then
  the name no longer says where the Phase stands.
- `10` correctly runs after `09`.
- `015` is *fifteen*. It runs after `02`, not between `01` and `02`.
- Two Phases with the same number is an error.

To **insert a step**, use **+** on the [canvas](canvas.md#adding-and-moving-a-phase) and drag the new Phase into place:
it renames the folders after it (`02_compute` → `03_compute`) and rewrites every file that names a
renamed folder. Adding or moving a Phase there numbers every Phase consecutively from `01`, so a
gap left by hand is closed at the same time. By hand, you do both yourself — and a `working:` path you miss fails that Phase at
run time with "input missing", because the check before a run can only see that the number is
earlier.

### What can be written as part of the definition

The agent chat, the canvas and the Files view may write only these paths, and are refused with a reason for
anything else:

- `agent.yml`, `CONTEXT.md`
- anything under `_config/`
- `phases/NN_name/phase.yml`, `phases/NN_name/CONTEXT.md`, `phases/NN_name/<file>.py`
- anything under `phases/NN_name/references/`
- `phases/NN_name/queries/<name>.json`

`runs/`, `chat.json` and `run.lock` are records of what ran and are never part of the definition.
A run's outputs can be edited, but only at a Gate, on the Run tab.

## A run

Every run gets its own folder under `runs/`, named by start time plus a short random suffix:

```
agents/sales-digest/
  runs/
    20261012T091500-3fa2c1/
      brief.md             the text the run was started with
      run.json             where the run is: status, current Phase, each Phase's state
      events.jsonl         everything that happened, one event per line, filed by Phase
      01_pull/
        output/            declared outputs — the next Phase can read these
        scratch/           anything else this Phase made — kept, but no later Phase sees it
      02_compute/
        output/
        scratch/
    latest -> 20261012T091500-3fa2c1
  chat.json                which chat authors this Agent
  run.lock                 held while a run is executing
```

- **`output/` vs `scratch/`**: a file a Phase declared in `outputs:` lands in `output/`.
  Anything else it wrote — a chart nobody declared, an intermediate CSV — lands in `scratch/`.
  Only `output/` is visible to later Phases.
- **`latest`** is a symlink for people in a terminal. Nothing in the portal reads it.
- **One run at a time per Agent.** `run.lock` is held while a run executes. Different Agents can
  run at the same time.
- The Phase list of a run is fixed when the run starts. Editing the Agent mid-run does not change
  a run that already exists.
