# The canvas is a view of the folder

The Agent canvas looks like a workflow builder — blocks, ports, connectors you drag — and the first
thing such a builder usually grows is a saved layout. This one has none, deliberately. Every
position is computed from the folder each time it is drawn, and nothing about the canvas is stored
anywhere: not in `praxis.db`, not in a `layout.json` beside `agent.yml`.

The reason is [0006](0006-an-agent-keeps-its-state-in-its-folder.md) applied once more. The
numbering of `phases/NN_name/` *is* the execution order. A stored position is a second statement of
that order, and the day someone drags Phase 3 to the left of Phase 2 without renaming anything, the
picture and the run disagree, and the picture is the one a person believes. A layout file would
also put a diff in git on every nudge, beside the prose that actually changes what an Agent does.

So the canvas only ever *asks*:

- **Dragging a Phase is a request to renumber folders.** The block snaps back until the server has
  renamed them — and rewritten every file that names a renamed folder — through
  `agents/structure.py`, after a confirm sheet showing exactly what will change. The sheet and the
  change come from the same function, so what is confirmed is what lands.
- **A connector is a request to edit `inputs:`.** Which block may feed which is the server's
  `feeds`, asked of `contract.may_read` — the rule `contract.load` refuses with — never the
  browser's idea of "to the right of". `agents/revise.py` makes the change round-trip with
  `ruamel.yaml`, so a person's comments in `phase.yml` survive it.
- **The order is not the canvas's to change while a Run is going or paused**, because
  `state.begin` fixed that Run's Phase list by folder name and `runner.advance` looks the next
  Phase up by it. A renamed folder would make the Run find nothing and call itself done.

What is given up: arranging blocks freely, drawing two independent Phases side by side, notes
pinned beside a block. The first two would describe an Agent that runs differently from how it is
drawn — Phases run one after another, by number — and the third belongs in `CONTEXT.md`, where the
model reads it too.
