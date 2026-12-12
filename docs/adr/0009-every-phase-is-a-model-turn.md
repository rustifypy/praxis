# Every Phase is a model turn

There is one kind of Phase. Every Phase is one `run_turn` on its `CONTEXT.md`.
Fixed work — the arithmetic that should come out the same every week — is a **prepared script**
listed under `scripts:`, which the Phase's prose tells the model to run with `run_prepared`.

The alternative was two kinds: a model Phase, one turn with the tools it asks for, and a script
Phase, which posts one named `.py` to the sandbox and calls no model, with every block labelled
*Model* or *Script*. It was rejected:

- **The classification is a second axis that says less than it seems.** A model Phase with a
  prepared script already runs the same code every time without approval, so the two kinds
  overlap. The label puts *how a step is executed* on the block, where the first thing someone
  needs to read is *what the step is for*.
- **A script Phase cannot adapt.** A brief that asks for a different week or a store-level
  cut meets a fixed file, so its author has to put the judgement in a model Phase before it — two
  Phases for one job. A model turn can run the prepared script for the usual brief and write its
  own for the unusual one, and the Run page flags that departure.
- **One execution path.** Two kinds would give `runner` a second function and failure mode,
  `revise` a second kind of file to create, and the contract refusals that only describe the two
  kinds disagreeing.

What is given up: a step that is pure computation costs one model call, and its determinism
rests on the prose telling the model to run the prepared script and on `Session.prepared`
matching the script's whole text — not on there being no model. An unattended Run can, in
principle, choose to write its own script where a script Phase could not; that choice is always
visible on the Run page, and it asks for approval before it runs.
