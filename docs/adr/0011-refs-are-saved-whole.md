# Refs are saved whole

The model used to live in a git repository inside the model store. `main` was generated and never
edited; a change was made on a branch, committed file by file, and merged back by fast-forward,
else rebase, else a replay onto a fresh branch off main. The editor had **Save**, **Validate**,
**Publish** and **Merge…**, and the merge dialog showed a patch.

There is now no git anywhere. The store (0.2.0) keeps each ref as immutable snapshots and a
revision number, and takes a model in one request: `PUT /refs/{ref}/model {files, if_rev}`.
A ref is a whole, independent copy. Making one copies another once; after that nothing relates
them. `main` is edited and saved like any other ref. Which ref a chat, a dashboard, a Run and a
build use when they name none is the **default ref**, a pointer on the deployment row.

Why:

- **Nothing read the history.** No route showed a log, nothing reverted to a commit, and the
  diff existed only to feed the merge dialog. Git was carrying a merge model the product did not
  need, and its cost was real: `main` being generated meant a rebase conflicted on files nobody
  touched, which is why `land` grew a third strategy.
- **The model is small and compiled whole.** Cube compiles every file of a ref together, so a
  change is only ever judged as a whole model. Saving it whole makes the unit of checking and the
  unit of writing the same thing. A per-file write followed by a commit could be interrupted
  between the two; one request cannot.
- **Many warehouses need many peers, not a trunk.** A ref per audience or per warehouse set is
  an independent copy someone chooses as the default, not a branch waiting to return to main.
- **Optimistic concurrency is enough.** `if_rev` turns a save over someone else's into a 409
  that keeps the draft, and a process-wide lock per ref turns two saves from this portal into
  "busy" rather than a race. A build waits for that lock rather than failing.

What is given up: there is no history, so "what did this ref look like last week" has no answer,
and an overwritten model is gone unless someone kept the files. There is no merge, so a change
made on a copy reaches `main` only by making the copy the default, or by making the same edit on
`main`. Upgrading needs a fresh volume and a fresh `praxis.db`: the store refuses a volume holding
`repo.git`, and the portal refuses a database from before `SCHEMA_VERSION` 1.

Do not reintroduce a merge between refs. If two refs need to converge, the answer is to save one
of them, not a three-way merge of generated YAML.
