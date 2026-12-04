# Build on the canvas

Open **Agents** and click an Agent's card; it opens over the full width, and **←** goes back to
the cards. Stay on the **Build** tab. The canvas draws the Agent's folder
as **blocks** joined by **connectors**, left to right in the order it runs:

- **Start** — the brief a run is given.
- **One block per Phase** — its number, whether it is a model or a script, its title (the first
  heading of its `CONTEXT.md`), the tools it asks for, and the files it writes.
- **Review** — a pause badge on the connector after a Phase with `review: required`.
- **Reference** — a file from the Agent's folder that a Phase follows, in a row under the Phases,
  each under the first Phase that reads it. Its connectors are drawn when you select it or a
  Phase that reads it; every block's **Reads** in the panel lists them either way.

A connector is one declared input: an arrow from the block that writes a file to the block that
reads it. Several files between the same two blocks are one connector labelled *n files*.

The canvas opens at a zoom where block text can be read. An Agent too long for that starts at its
brief; drag the background to see the rest, or use the zoom controls in the corner.

Nothing on the canvas is stored anywhere else. Where a block sits comes from its folder number, so
there is no layout to save and none to fall out of step with the files. Every change below is a
change to the files, and **Files** (beside **Canvas**) opens them, if you would rather edit by hand.

## The block panel

Click a block to see it in full in the panel on the right. The panel starts folded, so an Agent
opens on its whole graph; clicking a block or **Show panel** unfolds it, and **›** at its top folds
it again. For a Phase the panel is in sections — **Settings**,
**Prepared**, **Reads**, **Writes**, **Order** and **Files** — with **Delete this phase** last and
apart from the rest. You can change, in place:

| Setting | What it writes |
|---|---|
| **Kind** — Model or Script | `kind:`. Switching to Script asks for the `.py` it runs, names the tools and prepared work it drops (only a model uses them), creates the file if it is not there yet, and opens it |
| **Review** — on or off | `review: required` or `review: none`. On draws the review badge after it |
| **Tools** — query, python | `tools:` |
| **Reads** — × on a line | removes that input |
| **Writes** — add, × to remove, *may be empty* | `outputs:` and `may_be_empty:` |

Each change rewrites only the lines it touches; your comments in `phase.yml` stay. A change the
checks would refuse is refused before anything is written, and the reason appears at the top of the
panel — for example *sales.csv is read by 02_compute — disconnect it there first*.

## Drawing a connector

Drag from a block's right-hand port onto a later Phase.

- From **Start**, the Phase reads `brief.md`.
- From a **Reference**, the Phase follows that file.
- From a **Phase** that writes one file, the Phase reads it. If it writes several, the panel asks
  which.

A connector cannot point backwards: a Phase can only read what an earlier Phase wrote, so the drag
simply will not attach to an earlier block. A connector already broken in the files — reading a
later Phase, or a folder that does not exist — is drawn in red, with the reason on the reading
block.

## Adding, moving and deleting a Phase

A Phase's number is its folder name, so these rename folders — and every file that names a renamed
folder, `phase.yml` inputs and the prose in `CONTEXT.md` and scripts alike, is rewritten to match.

- **Add** — the **+** at the end of the row, or **Add before** / **Add after** in the panel. Give
  it a name and a kind; it starts with a `phase.yml` and a `CONTEXT.md` to fill in.
- **Move** — drag a Phase along the row, or **← Earlier** / **Later →** in the panel.
- **Delete** — **Delete this phase** at the bottom of the panel, then type the folder name. Inputs that read it are
  disconnected; prose that still mentions it is listed for you to edit.

Each opens a sheet that shows, before anything happens: the new order and what each folder was
called, the inputs that will be disconnected, and every file that will be rewritten. **Apply**
does exactly that.

It is refused when:

- a move would put a Phase before one it reads — the sheet names the connector;
- a run is going or paused — that run follows the folders by name. The canvas says which run;
  finish or delete it first. Finished and failed runs do not count;
- a file it would rewrite has unsaved changes in the editor.

## Run mode

The **Run** tab draws the same canvas for one run. See [Run an Agent](../user-guide/running-agents.md#the-run-on-the-canvas).
