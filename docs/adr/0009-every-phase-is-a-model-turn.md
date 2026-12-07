# Every Phase is a model turn

A Phase used to be one of two kinds. `kind: model` was one model turn with the tools it asked
for; `kind: script` posted one named `.py` to the sandbox and called no model at all. The canvas
labelled every block *Model* or *Script*, the panel had a switch between them, and adding a Phase
asked which it was.

There is now one kind, and the field is gone. Every Phase is one `run_turn` on its `CONTEXT.md`.
Fixed work — the arithmetic that should come out the same every week — is a **prepared script**
listed under `scripts:`, which the Phase's prose tells the model to run with `run_prepared`. A
`phase.yml` that still says `kind:` or `script:` is refused with what to write instead.

Why:

- **The classification was a second axis that said less than it seemed.** A model Phase with a
  prepared script already ran the same code every time without approval, so the two kinds
  overlapped. The label put *how a step is executed* on the block, where the first thing someone
  needs to read is *what the step is for*.
- **A script Phase could not adapt.** A brief that asked for a different week or a store-level
  cut met a fixed file, so its author had to put the judgement in a model Phase before it — two
  Phases for one job. A model turn can run the prepared script for the usual brief and write its
  own for the unusual one, and the Run page flags that departure.
- **One execution path.** `runner` had a branch, a function and a failure mode
  (`<script>.py exited <code>`) of its own; `revise` created script files; the contract had four
  refusals that only described the two kinds disagreeing. All of that is gone.

What is given up: a step that is pure computation now costs one model call, and its determinism
rests on the prose telling the model to run the prepared script and on `Session.prepared`
matching the script's whole text — no longer on there being no model. An unattended Run can, in
principle, choose to write its own script where a script Phase could not; that choice is always
visible on the Run page, and it asks for approval before it runs.
