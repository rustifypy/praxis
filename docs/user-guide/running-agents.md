# Run an Agent

An **Agent** is an AI agent for data work you repeat. It works in numbered **Phases**, and a person
checks the result of each before it goes on. To write one, see [Agent authoring](../agents/index.md).

Open **Agents**, click an Agent's card, and open the **Run** tab. An Agent marked *Not ready* has a
problem; the **Build** tab marks the block it is in.

The bar at the top of the tab picks which run you are looking at — the newest opens by itself —
toggles between **Canvas** and **Story**, and starts a **New run**.

## Start a run

Click **New run**, write a **brief** — what this run is for — and click **Start the run**:

> Focus on the North region, and say which stores drove the change.

The brief is saved with the run as `brief.md`. Phases that read it can change what they pull or
write; Phases that do not, run the same way every time.

A new run **waits** at the first Phase. Nothing executes until you press **Run** *first phase*.

A run can be shown two ways — **Canvas** and **Story**, toggled above it. Both read the same
record, and the header (status, the main action, the brief) is the same in each.

## The run on the canvas

The canvas from the **Build** tab, read-only, with each block saying how it went in this run:

<div class="ui">
<div class="ui-canvas">
<div class="ui-node done"><span class="ui-node-eyebrow"><span class="ui-node-num">01</span>Phase</span><span class="ui-node-title">Pull recent sales</span><span class="ui-node-sec"><i>Outputs 2</i><span><span class="ok">✓</span> sales_by_region_category_daily.csv</span><span><span class="ok">✓</span> sales_by_store_daily.csv</span></span><span class="ui-node-sec"><i>Guidance 1</i><span><b>Brief</b>brief.md</span></span><span class="ui-node-foot">01_pull/<span>Done · 38s</span></span></div>
<span class="ui-wire">2 files</span>
<div class="ui-node running"><span class="ui-node-eyebrow"><span class="ui-node-num">02</span>Phase</span><span class="ui-node-title">Compute week over week</span><span class="ui-node-sec"><i>Inputs 2</i><span><b>01</b>sales_by_region_category_daily.csv</span><span><b>01</b>sales_by_store_daily.csv</span></span><span class="ui-node-sec"><i>Outputs 4</i><span>→ wow_by_region.csv</span><span>→ wow_by_category.csv</span><span>+2 more</span></span><span class="ui-node-foot">02_compute/<span>Running…</span></span></div>
<span class="ui-wire">4 files</span>
<div class="ui-node waiting"><span class="ui-node-eyebrow"><span class="ui-node-num">03</span>Phase</span><span class="ui-node-title">Write the digest</span><span class="ui-node-sec"><i>Inputs 4</i><span><b>02</b>wow_by_region.csv</span><span><b>02</b>wow_by_category.csv</span><span>+2 more</span></span><span class="ui-node-sec"><i>Outputs 1</i><span>→ digest.md</span></span><span class="ui-node-foot">03_digest/<span>Not started</span></span></div>
</div>
</div>
<p class="ui-caption">A run partway through: 01 is done and ticks each file it wrote, 02 is working, 03 has not started. The foot of each block says how it went instead of listing its tools.</p>

| Block | Means |
|---|---|
| dimmed, *Not started* | the run has not reached it |
| pulsing, *Running…* | working now; the connector into it moves |
| green, *Done · 42s* | finished; each output it wrote is ticked ✓ |
| red, *Failed · 12s* | the run stopped here |
| amber, *Stale* | an earlier Phase was re-run or edited since this one ran |
| a pulsing pause badge on a connector | the run is paused here for your review |
| a ✓ badge on a connector | a review point the run has gone past |

Below the canvas is one Phase told in full — the same section as in the story. It follows the
run: the Phase working now, else the one that failed, else the one waiting for review. Click any
block to read another; everything in the next section works there too, including editing an
output at a review point and **Re-run from here**.

A run keeps the list of Phases it started with. If the Phases have been reordered since, the run is
shown as its story, because the canvas draws the Agent as it is now.

## The run story

<div class="ui">
--8<-- "docs/.snippets/ui-agents.html"
<div style="flex:1;min-width:0">
<div style="padding:14px 22px 10px;border-bottom:1px solid var(--line)">
<div class="ui-spread" style="margin-bottom:2px"><span class="ui-row"><span class="ui-btn ghost" aria-label="All agents">←</span><span class="ui-h2" style="margin:0">Weekly Sales Digest</span><span class="ui-tag ok">Ready</span></span><span class="ui-row"><span class="ui-chip">Build</span><span class="ui-chip on">Run</span></span></div>
<span class="ui-faint">3 phases · Produces a weekly sales digest with week-over-week movements by region and category.</span>
</div>
<div class="ui-toolbar"><span class="ui-input">Oct 14, 09:30 — done ▾</span><span class="ui-chip">Canvas</span><span class="ui-chip on">Story</span><span class="grow"></span><span class="ui-btn">New run</span></div>
<div class="ui-main">
<div class="ui-spread"><span><span class="ui-h2">Run of Oct 14, 09:30</span> <span class="ui-tag ok">done</span> <span class="ui-faint">3 of 3 phases done</span></span><span class="ui-btn">Delete run</span></div>
<p class="ui-faint">Finished. All 3 phases completed.</p>
<p class="ui-faint"><b>Brief</b> — Which North stores drove the change?</p>
<div class="ui-phase">
<div class="ui-phase-head"><span class="ui-mark">✓</span><b>01 · Pull</b><span class="ui-faint">A model turn that can query the data model.</span></div>
<div class="ui-label">What it did</div>
<ul class="ui-did"><li>Pulled total units sold and total revenue by date, region and category into sales_by_region_category_daily.csv · 392 rows</li><li>Pulled total revenue by date and store into sales_by_store_daily.csv · 812 rows</li></ul>
<div class="ui-label">What it produced</div>
<div class="ui-file"><span>sales_by_region_category_daily.csv</span><span class="ui-faint">392 rows</span></div>
<div class="ui-file"><span>sales_by_store_daily.csv <span class="ui-tag">may be empty</span></span><span class="ui-faint">812 rows</span></div>
</div>
<div class="ui-phase">
<div class="ui-phase-head"><span class="ui-mark">✓</span><b>02 · Compute</b><span class="ui-faint">A model turn that can run Python.</span></div>
<div class="ui-label">What it did</div>
<ul class="ui-did"><li>Ran the prepared script compute_wow.py</li></ul>
<div class="ui-label">What it produced</div>
<div class="ui-file"><span>wow_by_region.csv</span><span class="ui-faint">4 rows</span></div>
<div class="ui-file"><span>wow_by_category.csv</span><span class="ui-faint">6 rows</span></div>
<div class="ui-file"><span>wow_by_store.csv <span class="ui-tag">may be empty</span></span><span class="ui-faint">58 rows</span></div>
<div class="ui-file"><span>movers.csv</span><span class="ui-faint">10 rows</span></div>
</div>
<div class="ui-phase current">
<div class="ui-phase-head"><span class="ui-mark">✓</span><b>03 · Digest</b><span class="ui-faint">A model turn that writes from what it reads.</span></div>
<div class="ui-faint">Reads brief.md and four files from 02_compute · Follows _config/voice.md</div>
<div class="ui-label">What it produced</div>
<div class="ui-file"><span>digest.md</span><span class="ui-faint">1.8 kB</span></div>
</div>
</div>
</div>
</div>
</div>
<p class="ui-caption">A finished run of the <a href="../../agents/example/">weekly sales digest</a>. Pull and Compute run straight on; Digest is the last Phase, so its review setting has nothing to pause before and the run ends with the digest ready to read.</p>


**Story** tells the run Phase by Phase, top to bottom.

- The header shows status, *X of N phases done*, and the main action: **Run** *phase*,
  **Continue to** *phase*, or **Stop** while it works.
- A sentence says where things are: *Waiting for you. 02_forecast is done and paused for review;
  03_plan runs when you continue.*
- Each Phase section shows:
    - **Reads** — the brief, files from earlier Phases;
    - **Follows** — the References it obeys: the Agent's own files, the same every run;
    - **How** — *a model turn that can query the data model and run Python*, or *a model turn
      that writes from what it reads*;
    - **Prepared** — the queries and scripts written with the Agent;
    - **What it did** — plain sentences: *Pulled stock by store into stock_position.csv · 348
      rows*, *Ran the prepared script forecast.py*. A step marked **not the prepared one** is
      the agent doing something different from the prepared work — read why in its output;
    - **What it produced** — each output, with its row count and a preview. *Also saved, but not
      passed on* lists files in `scratch/`.

The page re-reads the run every two seconds while it works.

## Review points

A Phase with `review: required` ends at a **review point**. The run stops: *Paused here for your
review.*

1. Read what the Phase produced.
2. If something is wrong, click **Edit** on an output, fix it, and **Save — the next phase reads
   this**. Only the Phase just before the review point can be edited.
3. Click **Continue to <next phase>**.

A review point is written to disk, so it survives a portal restart.

## Script approval

A Phase that writes its **own** script asks first: *Wants to run a script. Read it, then
decide.* — **Run**, **Always in this chat**, or **Decline**. A prepared script that is unchanged
runs without asking. An approval waiting when the portal restarts fails the Phase.

## When something goes wrong

A failure stops the run where it is: *Stopped at 02_forecast: declared output has no rows:
forecast.csv. Fix the cause, then use "Re-run from here" on that phase.* See
[What fails a Phase](../agents/failures.md) for every message.

- **Re-run from here** points the run back at that Phase. Phases after it that had finished become
  **stale** — still readable, but they may no longer follow from what came before. Press **Run**
  to go on.
- **Stop** ends the Phase now, as a failure: *stopped by the user*.
- **Delete run** (type `delete`) removes the run's folder. A run that is going must be stopped
  first.

Every run is kept as files under the Agent's `runs/` folder: the brief, each Phase's outputs, and a
log of every step.
