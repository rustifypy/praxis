# Change the model

Open **Setup → Model**. The model editor shows the model's YAML files, grouped as **Cubes** (*one
per table, append-only*) and **Views** (*what a question can reach*), each under its warehouse's
folder.

The model can have several **refs** — whole, independent copies of it, each compiled and served
by Cube on its own. `main` is the first; make others for a different audience or to try a change
without touching what everyone reads. **Every ref is edited and deployed the same way, `main`
included.** The **default** ref (marked *default* in the picker) is what new chats, dashboards
and Agents start on, and what a build or an MCP connection uses when it names none.

<div class="ui">
--8<-- "docs/.snippets/ui-data.html"
<div class="ui-main" style="padding:0">
<div class="ui-toolbar"><span class="ui-btn">Sales <span class="ui-tag">default</span> ▾</span><span class="grow"></span><span class="ui-btn">Validate</span><span class="ui-btn primary">Deploy 1</span></div>
<div class="ui-split">
<div class="ui-files"><div class="ui-group">Cubes</div><div class="ui-item">dim_items.yml</div><div class="ui-item">dim_stores.yml</div><div class="ui-item on ui-dirty">fact_daily_sales.yml</div><div class="ui-group">Views</div><div class="ui-item">daily_sales.yml</div></div>
<div class="ui-editor"><span><span class="k">measures</span>:</span><span>  - <span class="k">name</span>: total_revenue</span><span>    <span class="k">sql</span>: revenue</span><span>    <span class="k">type</span>: sum</span><span class="add">  - <span class="k">name</span>: gross_margin</span><span class="add">    <span class="k">sql</span>: "{CUBE}.revenue - {CUBE}.cost"</span><span class="add">    <span class="k">type</span>: sum</span><span class="add">    <span class="k">description</span>: <span class="s">Revenue minus cost of goods.</span></span><span>  - <span class="k">name</span>: total_units_sold</span><span>    <span class="k">sql</span>: units</span></div>
<div class="ui-assist"><div class="ui-faint">Assistant</div><div class="ui-user" style="margin:8px 0;max-width:100%">Add a gross margin measure to daily sales</div><div class="ui-tool"><div class="ui-tool-head"><span class="ui-mark">✓</span><span class="ui-tool-label">Reading cubes/retail/retail_fact_daily_sales.yml</span></div></div><div class="ui-tool"><div class="ui-tool-head"><span class="ui-mark">✓</span><span class="ui-tool-label">Compiling the proposed model</span></div></div><div class="ui-proposal"><b>Change</b> <code>cubes/retail/retail_fact_daily_sales.yml</code> <span class="ui-tag ok">+4</span> <span class="ui-tag bad">−0</span><div style="margin-top:6px"><span class="ui-btn">Review</span></div></div></div>
</div>
<div class="ui-banner good" style="margin:0;border-radius:0">Cube compiled it. Nothing is deployed yet.</div>
</div>
</div>
</div>
<p class="ui-caption">Editing the ref <code>sales</code>, the default: one file changed and validated, ready to deploy. The assistant on the right proposed the change; it never writes a file itself.</p>

## The cycle

```mermaid
flowchart LR
    E[Edit files<br/>or ask the assistant] --> V[Validate<br/>Cube compiles it]
    V --> S[Deploy<br/>a new revision of the ref]
    E --> S
    E -. Revert / Discard .-> E
```

1. **Pick a ref** from the picker at the top left, or **New ref…** to copy one: give it a name
   (`sales` — lowercase letters, digits and dashes, starting with a letter), an optional label,
   which ref it is a **Copy of**, and what it **Copies** — **Everything on it**, **Whole
   warehouses**, or **Cubes and views of one warehouse** (with **Add what's needed** when what
   you picked names something you did not). There can be at most 16 refs.
2. **Edit.** Open a file from the tree and type, or click **+ View** for a new view (with several
   warehouses, there is one per warehouse, such as **+ View in retail**). Or ask the assistant on
   the right. The first key you type in a file asks *Start editing this file?*, so a stray key in a
   file you are only reading changes nothing; say yes and what you typed lands. The files are the
   model the ref serves, so every change shows inline against what it serves — the served line
   struck through, yours beneath it — with **Undo** beside each one, until you deploy. **Ctrl-S**
   writes what you typed into this machine's draft of the ref; nothing compiles yet.
3. **Validate** asks Cube to compile the whole draft on a throwaway ref, and checks every saved
   dashboard query against it. Nothing is deployed. *Cube compiled it. Nothing is deployed yet.*
4. **Deploy N** does the same check and, if it passes, stores the whole draft as the ref's next
   revision. Cube serves it on that ref within seconds — no restart. *N* counts the files that
   differ from what is deployed.

Both buttons write what you typed into the draft first, so you never validate or deploy something
other than what is on screen. The **Problems** panel under the editor lists what is wrong:
errors that stop it compiling, and things that compile but fail later — including *N of M saved
queries would break*, with the closest member names. A deploy that would break saved queries is
offered as the red **Deploy anyway, breaking N**. Prefer fixing the tiles first.

Deploying a ref that dashboards or agents were made on first names them and asks to go on; it is a
warning, not a refusal.

There is no merge. Every chat, dashboard and agent is made on one ref and stays on it. **Make …
the default…** from the picker changes only what new ones start on; nothing already made moves.

## Rules Cube enforces through the editor

- **Cubes are append-only.** Add members and descriptions; do not rename or remove. Dashboards
  and saved queries depend on the names.
- **Views can be changed freely.**
- Files must be `cubes/<key>/*.yml` or `views/<key>/*.yml`. Cube compiles every YAML under the model, and one
  stray file elsewhere would take it to zero cubes.
- A multi-column `sql:` expression needs `{CUBE}.` before each column, or it fails with an
  ambiguous-column error once a join is involved.

## Deleting a file

**Delete file** above an open file marks it for deletion: the editor says it *will be deleted
when you deploy*, and **Revert** keeps it. Nothing is removed until **Deploy**. A view can be
deleted; a cube cannot, because cubes are append-only and saved queries may name its members, so
Validate and Deploy refuse it.

## Undoing

There is no history: once deployed, the previous revision is gone. Copy a ref first (**New ref…**)
if you want to keep what is there.

| Where | Does |
|---|---|
| **Undo** (beside a change) | Put that one change back to what the ref serves |
| **Revert** (solid dot — typed, not in the draft) | Undo your typing in that file |
| **Discard** (hollow dot — in the draft, not deployed) | Reset that file to what was deployed when you opened the ref |
| Delete ref (bin icon) | Names the dashboards and agents made on it, then asks you to type the name. Its editor chats are deleted. Its chats, dashboards and agents are not moved: each says its ref was deleted when opened, and asks for another. `main` and the default cannot be deleted |

**Someone else deployed first.** If the ref was deployed elsewhere after you opened it — in another
tab, or by a build — Deploy is turned off and a banner says so. Your edits stay: copy what you
need, **Discard draft**, and apply them again to the deployed version. A deploy already in progress
on the same ref answers *busy*; try again in a moment.

## The assistant

The right-hand pane is an assistant for the model on the ref you are on. *It reads before it
proposes, and every change comes back as a diff for you to accept. It cannot deploy.* It keeps no
history: each visit starts an empty chat. Try:

- *Which members have no description yet?*
- *What measures is this model missing?*
- *Make a view of the main fact table and its dimensions*

Each proposal is a card — **Change path +a −r** — with **Review**, which opens a diff where you
accept or reject each change. Accepted text is an ordinary edit: Validate and Deploy as usual.

## Files Cube is not serving

A file that is in the model but that Cube is not serving — usually one it could not compile — is
named in a banner above the files: *In the model but not being served*. **Validate** says why.

A build Cube refused deploys nothing; the model it made is kept so you can read why. The ref
picker lists it under **Builds Cube refused**, read-only.

## When the warehouse changes

A model is written from the warehouse's tables as they were read, so a table or column added
since is not in it, and one dropped since still is. **Setup → Warehouses →** a warehouse shows
both:

- **Re-read**, beside **Tables**, reads the warehouse's tables again. It changes no model.
- **Changes since the model** compares the tables last read with that warehouse's cubes on a
  ref (the default unless you pick another), including edits in its draft not yet deployed. It
  appears only when they differ.

**New in the warehouse** lists new tables and columns, ticked. **Add *n* to the draft** writes them
into the ref's draft: a new table as a cube the way a build makes it (a count, a dimension per
column, joins to the tables already modelled), and a new column appended to its cube's
dimensions. Nothing already in a file is changed, and nothing is served until you review the
changes in the Model editor and **Deploy**. A join from an existing cube to a new table is not
added; ask the editor's chat for it.

![Re-read finds a new table and a new column, Add to the draft writes them, and the Model editor shows the new cube and the appended column](../assets/model/warehouse-changes.gif)

**Gone or changed in the warehouse** lists what the model still reads that the warehouse no
longer has, or reads as another type, with every view, cube, tile and Agent query that names
it. Queries that read these fail in the warehouse, and Validate does not catch them, because
Cube compiles a model without querying the warehouse. Fix them in the Model editor.

A cube defined by a `sql:` query, rather than a table, is not compared.

A warehouse is built once, when it is added. After that, a change in it is added from **Changes
since the model**; nothing builds its model again. Only one build runs at a time across the
machine, and **Setup** on the rail shows a dot while one is running.
