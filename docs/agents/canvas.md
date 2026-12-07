# Build on the canvas

Open **Agents** and click an Agent's card; it opens over the full width, and **←** goes back to
the cards. Stay on the **Build** tab. The canvas draws the Agent's Phases as **blocks** joined by
**connectors**, left to right in the order they run. Only Phases are blocks; everything a Phase
uses is written in its own block, top to bottom:

<div class="ui">
<div class="ui-canvas" style="justify-content:center;gap:0">
<span class="ui-wire">2 files</span>
<div class="ui-node on" style="flex-basis:250px"><span class="ui-node-eyebrow"><span class="ui-node-num">02</span>Phase</span><span class="ui-node-title">Compute week over week</span><span class="ui-node-brief">Turn daily sales into week-over-week changes and the top movers.</span><span class="ui-node-sec"><i>Inputs 2</i><span><b>01</b>sales_by_region_category_daily.csv</span><span><b>01</b>sales_by_store_daily.csv</span></span><span class="ui-node-sec"><i>Outputs 4</i><span>→ wow_by_region.csv</span><span>→ wow_by_category.csv</span><span>+2 more</span></span><span class="ui-node-sec"><i>Guidance 2</i><span><b>Brief</b>brief.md</span><span>_config/voice.md</span></span><span class="ui-node-sec"><i>Prepared 1</i><span><b>script</b>compute_wow.py</span></span><span class="ui-node-foot">02_compute/<span>python</span></span></div>
<span class="ui-wire">4 files</span>
</div>
</div>
<p class="ui-caption">One block. The connector coming in carries its two Inputs; the one going out carries its Outputs to a later Phase. Guidance and Prepared come with the block itself.</p>

- **Its number and title**, then the first paragraph of its `CONTEXT.md` — what its model is told
  to do. A block whose `CONTEXT.md` opens with no paragraph says so, because a Phase that does not
  say what it is for is one the model has to guess.
- **Inputs** — the files earlier Phases write during a run and hand to this one, one per line,
  tagged with the number of the Phase that wrote it (**01**). They are exactly what the connectors
  coming in carry.
- **Outputs** — one line per file it writes. In a run, a file that has landed turns green.
- **Guidance** — what the model reads to steer its work, given to the block itself rather than
  handed on by a Phase: this run's brief first, tagged **Brief**, then the Agent's own files it
  follows — its References — such as `_config/voice.md` or a `references/` file in its folder.
  The brief changes with every run; the References are the same in each.
- **Prepared** — the queries and scripts written with the Agent, tagged **query** or **script**.
- **At the foot**, its own folder (`02_compute/`, which holds its `CONTEXT.md` and `phase.yml`) and
  the tools it may use; in a run, how the Phase went.

Inputs and Outputs are what passes between Phases in a run; Guidance and Prepared are what the
block itself is given.

A section with nothing in it is left out. Each shows up to three lines, then *+n more*; the panel
lists them all. Every block in a row is the same height, so the connectors run straight.

Between blocks:

- **A connector** is one or more files handed from an earlier Phase to a later one, labelled *n
  files*. The brief and References are not drawn; the reading block names them.
- **Review** — a pause badge on the connector after a Phase with `review: required`. The last
  Phase gets none: the run ends there, so there is nothing to pause before.

The canvas opens at a zoom where block text can be read. An Agent too long for that starts at its
first Phase; drag the background to see the rest, or use the zoom controls in the corner.

Nothing on the canvas is stored anywhere else. Where a block sits comes from its folder number, so
there is no layout to save and none to fall out of step with the files. Every change below is a
change to the files, and **Files** (beside **Canvas**) opens them, if you would rather edit by hand.

## The block panel

Click a block to see it in full in the panel on the right. The panel starts folded, so an Agent
opens on its whole graph; clicking a block or **Show panel** unfolds it, and **›** at its top folds
it again. For a Phase the panel has the same sections as the block, in full — **Inputs**,
**Outputs** (with who reads each file), **Guidance** and **Prepared** — then **Settings**
(review and tools) and **Files** (`phase.yml` and `CONTEXT.md`). As on the block, a section with
nothing in it is left out. **Open** on a Reference or a prepared file opens it in **Files**.

The panel shows; it does not edit. An Agent changes in two places:

- **Chat**, beside **Block**: ask for what you want — *pause for review after 02*, *let 03 read
  the brief*, *03 should follow `_config/voice.md`*, *delete 04* — and the agent chat rewrites the
  files and tells you whether the Agent still runs.
- **The canvas**: drag a connector to hand a file to a later Phase, drag a block to move it, and
  **+** to add one.

To delete a Phase, ask in **Chat**. It removes the folder, renumbers the Phases after it and fixes
every input that named them; a Phase still reading the removed one keeps the Agent from being
*Ready* until it is fixed.

Either way a change the checks would refuse is refused before anything is written, and the reason
appears at the top of the panel or in the chat — for example *01_pull/output/notes.md is not one
of 01_pull's outputs*.

## Drawing a connector

Drag from a Phase's right-hand port onto a later Phase. If the first writes one file, the second
reads it; if it writes several, the panel asks which. The brief and References are not drawn, so
ask for them in **Chat**.

A connector cannot point backwards: a Phase can only read what an earlier Phase wrote, so the drag
simply will not attach to an earlier block. A connector already broken in the files — reading a
later Phase, a Phase folder that is not there, or a file that Phase does not declare in `outputs:` —
is drawn in red, with the reason on the reading block. The same check stops the Agent being
*Ready*, so a Phase removed in the chat while a later one still reads it is caught here, not
halfway through a run.

## Adding and moving a Phase

A Phase's number is its folder name, so both rename folders — and every file that names a renamed
folder, `phase.yml` inputs and the prose in `CONTEXT.md` and scripts alike, is rewritten to match.

- **Add** — the **+** at the end of the row. Give it a name; it starts with a `phase.yml` and a
  `CONTEXT.md` to fill in.
- **Move** — drag a Phase along the row.

Each opens a sheet that shows, before anything happens: the new order, what each
folder was called, and every file that will be rewritten. **Apply** does exactly that.

It is refused when:

- a move would put a Phase before one it reads — the sheet names the connector;
- a run is going or paused — that run follows the folders by name. The canvas says which run;
  finish or delete it first. Finished and failed runs do not count;
- a file it would rewrite has unsaved changes in the editor.

## Run mode

The **Run** tab draws the same canvas for one run. See [Run an Agent](../user-guide/running-agents.md#the-run-on-the-canvas).
