# HTTP

Every route below needs the portal token — `?token=<token>` once, after which the
`praxis_token` cookie (HTTP-only, SameSite=Strict) carries it — except `GET /api/healthz`.
Without it: ``401 Unauthorized. Open the URL printed by `praxis`.``

Errors are JSON `{"detail": "..."}`. Statuses worth knowing everywhere:

| Status | Means |
|---|---|
| 409 `a job is running — wait for it to finish` | a model build holds the machine-wide job lock |
| 503 `no Cube deployment is configured` | no model store address is stored |
| 503 / 502 (model store) | the model store did not answer (503), or answered with an error (502) — never the store's own status, since its 401 or 404 is about its side |
| 503 (sandbox) | the sandbox is not configured or did not answer |
| 422 | the request body failed validation |

**Streaming routes** answer `text/event-stream`: `data: {event}\n\n` frames carrying the
[event format](../architecture/events.md). They are POSTs, read with `fetch`. Closing the
connection cancels the turn.

The route list is held by `tests/surface.json`, and `tests/test_docs.py` fails when a route there
is missing from this page.

## Onboarding — `/api/onboarding`

| Method | Path | Does |
|---|---|---|
| GET | `/api/onboarding/setup` | The wizard's five steps in order — `model`, `warehouse`, `semantic`, `sandbox`, `data_model` — each with `done`, and `onboarded` when all are. Each is read off what is true now, so a cleared key or a deleted model reopens its step. Answers before the first warehouse |
| GET | `/api/onboarding/assistant` | The language model, the limits and every provider's form: `preferences`, `defaults`, `locked` (each preference the environment sets, with its variable), `in_use`, `answering`, `problems`, and per provider its fields, whether its package is installed, and the model it last answered with. A key is only ever `set` and its last four characters |
| PUT | `/api/onboarding/assistant` | Set preferences. Body `{values}`, where `null` puts one back to its default. 400 for one the environment sets, or a `query_model` whose provider has not answered a test; 422 with the bound for a value out of range |
| POST | `/api/onboarding/assistant/providers/{prefix}/check` | Send one short message to the model as typed. Body `{model, values, use}`; a blank key keeps the stored one. Stored only if it answers, and with `use` made the model praxis answers with. Returns `{ok, detail | seconds, assistant}`. 404 for an unknown provider |
| DELETE | `/api/onboarding/assistant/providers/{prefix}/key` | Forget a provider's key; it has to answer a test again. 400 when the environment sets it |
| GET | `/api/onboarding/deployment` | Addresses, health, what is being served, `pending_apply`, the default ref and every warehouse; `null` before the first warehouse is added |
| POST | `/api/onboarding/deployment/applied` | "I've run the hand-over again": forgets removed keys from `pending_apply` and checks every key still pending, settling each that passes |
| GET | `/api/onboarding/deployment/{service}/compose` | Download the compose file for `semantic` or `sandbox`. The semantic file declares every warehouse as a data source. **The only route that returns secret values** — the deployment's own; every warehouse password is `""  # fill in`, since praxis keeps none. No side effects. 404 before the first warehouse; 503 if it cannot be rendered |
| PUT | `/api/onboarding/deployment` | Check and store `{store_url, sandbox_url}`. Returns `{checked, deployment}`; only addresses that pass are saved |
| GET | `/api/onboarding/warehouses` | Every warehouse: label, driver, setting names (never values), steps, last check, the ref it was last built on, and the refs holding its folders |
| POST | `/api/onboarding/warehouses` | Add a warehouse. Body `{key, label, description, driver, values}`. The first one mints the deployment's three secrets. Marks the key pending until the hand-over is run again. 400 for a bad key, a refused driver or variable, or a missing setting; 409 for a key in use, a key whose removal is incomplete, or more than eight warehouses |
| PATCH | `/api/onboarding/warehouses/{key}` | Edit label, description or settings; a blank value keeps what is stored. A changed setting forgets the last check and marks the key pending. A new `driver` replaces the settings and forgets every step and cached table; 409 once the warehouse is modelled |
| DELETE | `/api/onboarding/warehouses/{key}` | Remove a warehouse from every ref, the tiles naming it with it, then its row. Without `?confirm=`, or with an id that no longer matches, 409 with `{message, plan}`: the refs holding it, those it would leave empty, every tile naming it (`already_broken` when it fails now), Agents' prepared queries naming it (listed, never touched), drafts with unsaved edits under its folders, and the `removal_id` confirming exactly that. With the matching id, starts the `remove` job. 409 while a removal of it is incomplete |
| POST | `/api/onboarding/warehouses/{key}/remove/retry` | Run an incomplete removal again from what was confirmed when it began. 409 when it is not being removed, or nothing was confirmed (then it is whole again) |
| POST | `/api/onboarding/warehouses/{key}/check` | Whether the running Cube can query this warehouse, recorded as its last check. A check that passes after the key was marked pending settles it |
| GET | `/api/onboarding/warehouses/{key}/tables` | The cached tables for the picker, and `read_at`, when they were read. Never opens the warehouse |
| GET | `/api/onboarding/warehouses/{key}/drift` | What changed in the warehouse since the model on `?ref=` (blank: the default) was written, compared against the cached tables: `new_tables`, `new_columns`, `missing_tables`, `missing_columns` and `retyped`, each missing one with `used_by` (views, cubes, tiles and Agents' prepared queries naming it), plus `unread` cubes that read a query. Reads the ref's draft, so an undeployed edit counts. Never opens the warehouse |
| POST | `/api/onboarding/warehouses/{key}/drift` | Add new tables and columns to a ref's draft. Body `{ref, tables, columns}`: tables as `schema.table`, columns as `cube.column`, each one `GET …/drift` offered. A table becomes the cube a build would emit; a column is appended to its cube's dimensions, keeping the file's comments. Deploys nothing. Returns `{ref, cubes, columns, files, notes}`, the notes saying what was not added. 400 when the draft would not pass the edit checks; 409 while the ref is being deployed |
| POST | `/api/onboarding/warehouses/{key}/closure` | Tables a selection pulls in through joins, and tables nothing can join to. Body `{schema_name, tables}` |
| GET | `/api/onboarding/pipeline/job` | The running job and its buffered lines; `{"id": null}` when idle |
| DELETE | `/api/onboarding/pipeline/job` | Cancel the running job |
| GET | `/api/onboarding/pipeline/job/stream` | The job's narration as SSE, replayed from the buffer on connect |
| POST | `/api/onboarding/pipeline/{key}/{stage}` | Start a stage (`read`, `cubes`, `describe`, `views`) for one warehouse. Body `{schema_name, tables, ref}`: a blank schema is the driver's default, a blank ref the default ref. The build replaces only that warehouse's folders on that ref. `describe` and `views` run only on the ref `cubes` last built on. 404 unknown stage or warehouse; 409 a job is already running, or the warehouse is being removed |

## Model editor — `/api/ide`

Every ref is edited and deployed the same way, `main` included. A ref is deployed whole: its draft is
compiled on a throwaway `check-…` ref, checked against saved queries, then stored as one new
revision. Throwaway `check-…`/`probe-…` refs are never listed, and every route but the rejected-build view answers 404 for one.

Workspace refusals map to: `ref` → 404, `path` → 400, `missing` → 404, `rejected` → 400,
`store` → 502, `stale` → 409, `changed` → 409. Three more statuses the editor reads:

| Status | Means |
|---|---|
| 409 `… is busy` | another deploy of the same ref is in progress; try again |
| 409 `… changed since you opened it` | the ref was deployed elsewhere after this draft was opened; the edit is kept |
| 410 | the ref no longer exists (deleted, or a default pointer naming a ref the store dropped) |

| Method | Path | Does |
|---|---|---|
| GET | `/api/ide/model` | The compiled model on `?ref=` (blank means the default ref). 200 with `serving: false` when Cube is down |
| GET | `/api/ide/model/summary` | One line per entity on the default ref |
| GET | `/api/ide/refs` | `{default, max_refs, refs, rejected}`. Each ref carries `label`, `description`, `created_from`, `rev`, whether its draft is `dirty`, the `warehouses` whose folders it holds, its `stray` paths (model files outside every warehouse's folders, which Cube still compiles), and what `uses` it (boards and Agents by name, counts of chats and editor chats). `rejected` lists the check refs a build kept |
| POST | `/api/ide/refs` | Create a ref as a copy. Body `{name, label, description, from, selection, warehouses, entities}`; `from` blank copies the default. `selection` is `everything` (the default), `warehouses` (each listed key's folders) or `entities` (the listed cubes and views of one warehouse, refused unless everything they name is listed too). 400 for a bad or taken name, 409 past `max_refs` or while a warehouse is being removed, 410 when `from` is gone |
| GET | `/api/ide/refs/{ref}/selectable` | What a new ref may copy from this one, by warehouse: each entity's `name`, `kind` and `needs`, every entity it names transitively. 410 for a ref the store no longer has |
| DELETE | `/api/ide/refs/{ref}` | Without `?confirm=true`, answers what uses the ref and deletes nothing. `uses` names the `boards` and `agents` made on it and counts its `chats` and `editor_chats`. With it, deletes the ref, its draft and its editor chats; its chats, boards and Agents keep naming it and ask for another ref when opened, and its MCP connection is revoked. 409 for `main`, the default, or a ref a build is writing |
| POST | `/api/ide/refs/{ref}/default` | Make the ref the default — what new chats, boards and Agents start on. Answers `{moved, default}`; nothing already made moves. 409 for a ref that does not compile |
| POST | `/api/ide/refs/{ref}/deploy` | **Deploy**: compile the whole draft, check saved queries, store it as one revision, served from the next query. Body `{force}`. 200 with `ok: false` when Cube rejects it or it breaks saved queries; `force` deploys past the latter |
| GET | `/api/ide/refs/{ref}/rejected` | A model a build could not install, kept read-only at its `check-…` ref: its files and Cube's error. 404 for any other ref |
| GET | `/api/ide/files` | Files on `?ref=`, with draft state (`dirty`, `deleted`, `stale`) |
| GET | `/api/ide/files/{path}` | Read a file from the draft: `text`, and `origin` — what the ref served when the draft was opened, which the editor shows changes against; null for a file the draft added |
| PUT | `/api/ide/files/{path}` | Save a file into the draft. Body `{ref, text}`. Compiles nothing |
| DELETE | `/api/ide/files/{path}` | Remove a file from the draft |
| POST | `/api/ide/discard` | Reset the draft, or one `path` of it |
| POST | `/api/ide/check` | **Validate**: compile the draft on a throwaway ref and check saved queries. Deploys nothing. 200 even when rejected |
| POST | `/api/ide/chats` | Create a model-editor chat bound to a ref. 410 when the ref is gone |
| POST | `/api/ide/chats/{chat_id}/messages` | One editor turn, SSE. Body `{question}` |

## Chats — `/api/chats`

| Method | Path | Does |
|---|---|---|
| GET | `/api/chats` | Question chats, most recent first |
| POST | `/api/chats` | Create a chat. Body `{title, ref}`; `ref` blank is the default as it is now, stored by name |
| PATCH | `/api/chats/{chat_id}` | Rename. Body `{title}` |
| PUT | `/api/chats/{chat_id}/ref` | Choose the ref it asks. Body `{ref}`. 409 once anything has been asked in it, unless its ref was deleted |
| DELETE | `/api/chats/{chat_id}` | Delete the chat, its events and results, and its sandbox workspace |
| GET | `/api/chats/{chat_id}/events` | The transcript |
| POST | `/api/chats/{chat_id}/messages` | One question turn, SSE. Body `{question, files}` |
| POST | `/api/chats/{chat_id}/stop` | Cancel the turn in flight |
| POST | `/api/chats/{chat_id}/approve` | Answer what a step is asking: a script approval, or whether two warehouses' columns are one key. Body `{decision: "yes" \| "always" \| "no"}`; `always` stops scripts asking, never a lookup. 404 if the chat has no turn |
| POST | `/api/chats/{chat_id}/files` | Upload (multipart `file`) to the sandbox; returns its profile. 413 over 100 MB |
| GET | `/api/chats/{chat_id}/files/{path}` | Download a workspace file |
| GET | `/api/chats/{chat_id}/preview/{path}` | The head of a workspace file, as a table or text |
| DELETE | `/api/chats/{chat_id}/files/{path}` | Delete a workspace file |

## Results — `/api/results`

| Method | Path | Does |
|---|---|---|
| GET | `/api/results/{result_id}` | One page of a stored result: `?offset=&limit=` (default 200) |
| GET | `/api/results/{result_id}/csv` | The whole result as CSV |

A result is addressed by id alone because the browser finds it from a `tool_end` event.

## Dashboards — `/api/dashboard`

| Method | Path | Does |
|---|---|---|
| GET | `/api/dashboard` | Boards, with tile count and last refresh |
| POST | `/api/dashboard` | Create a board. Body `{title, ref}`; `ref` blank is the default as it is now, stored by name, and its tiles are read and refreshed on it |
| GET | `/api/dashboard/{dashboard_id}` | Tiles, layout, last rows, and a compile pass over every tile |
| PATCH | `/api/dashboard/{dashboard_id}` | Rename |
| PUT | `/api/dashboard/{dashboard_id}/ref` | Choose the ref its tiles are asked of. Body `{ref}`. 409 once it has a tile, unless its ref was deleted |
| DELETE | `/api/dashboard/{dashboard_id}` | Delete |
| POST | `/api/dashboard/{dashboard_id}/refresh` | Run every tile — all compile or none execute. 502 when Cube is not answering |
| POST | `/api/dashboard/{dashboard_id}/layout` | Save a layout version. Body `{spec, note}`. 400 with the validation errors |

## Agents — `/api/agents`

| Method | Path | Does |
|---|---|---|
| GET | `/api/agents` | Every Agent, with whether it runs and its errors and warnings |
| POST | `/api/agents` | Create an Agent folder. Body `{name, title, description, ref}`; `ref` blank is the default as it is now, written into `agent.yml`. 400 for a name that is not lower case letters, digits and hyphens, or is `chats`; 409 if it exists |
| PUT | `/api/agents/{agent}/ref` | Choose another ref for an Agent whose ref was deleted, written into `agent.yml` with its comments kept. Body `{ref}`. 409 while its ref still exists |
| GET | `/api/agents/{agent}` | One Agent, with `graph`: its blocks and connectors as the canvas draws them |
| GET | `/api/agents/{agent}/files` | Its definition files — never `runs/`, `chat.json` or `run.lock` |
| GET | `/api/agents/{agent}/files/{path}` | Read one, as text. 400 for a path that is not part of a definition; 404 when it is not there |
| PUT | `/api/agents/{agent}/files/{path}` | Write one, then re-check the Agent. Body `{text}`. Returns `{path, ok, errors, warnings}`; `ok` is about the Agent, and the file is written either way. 400 for a path that is not part of a definition; 409 for an `agent.yml` that changes `ref:` while that ref exists |
| POST | `/api/agents/{agent}/structure/proposal` | What inserting or moving a Phase would do. Body `{op, phase, at, name}`, `op` one of `insert`, `move`. Returns `{order, renames, created, rewritten, refused}` and changes nothing |
| POST | `/api/agents/{agent}/structure` | Do it: renumber the folders and rewrite every mention of a renamed one. 409 while a run is running or paused; 422 for any other refusal, having moved nothing |
| PATCH | `/api/agents/{agent}/phases/{dir_name}` | Connect inputs to one Phase — a connector drawn on the canvas — comments in its `phase.yml` kept. Body `{connect}`. 422 in the contract's words, writing nothing, for a connection it would refuse. Returns `{path, ok, errors, warnings}` |
| GET | `/api/agents/{agent}/runs` | Its runs, newest first |
| POST | `/api/agents/{agent}/runs` | Start a run. Body `{brief}`. Returns `{run_id, current}`. 422 if the Agent cannot run |
| GET | `/api/agents/{agent}/runs/{run_id}` | `run.json`, plus the brief, `editable` (the Phase whose output may be edited now, or blank), and for each Phase its plan and the files in its `output/` and `scratch/` |
| DELETE | `/api/agents/{agent}/runs/{run_id}` | Delete a run's folder and its sandbox workspace. 409 while it is streaming |
| GET | `/api/agents/{agent}/runs/{run_id}/events` | The run's `events.jsonl` |
| POST | `/api/agents/{agent}/runs/{run_id}/advance` | Run Phases until the next Gate, SSE. 409 if done, failed, or already going |
| POST | `/api/agents/{agent}/runs/{run_id}/stop` | Stop the Phase in progress |
| POST | `/api/agents/{agent}/runs/{run_id}/approve` | Answer a script approval. Body `{choice}` (default `"no"`). 409 when nothing on the run is waiting |
| GET | `/api/agents/{agent}/runs/{run_id}/artifacts/{path}` | Read a Phase's output, as text. `path` is `NN_name/output/<file>`; 400 for anything else |
| PUT | `/api/agents/{agent}/runs/{run_id}/artifacts/{path}` | Edit an output at its Gate. Body `{text}`. 409 if the run is not paused at a Gate, or the file is not the output of the Phase before it. Later Phases become stale |
| GET | `/api/agents/{agent}/runs/{run_id}/preview/{path}` | The head of a Phase's output, with every row counted |
| POST | `/api/agents/{agent}/runs/{run_id}/phases/{dir_name}/rerun` | Point the run back at a Phase and mark every done Phase after it stale. Does not execute it — `advance` does. 404 for a Phase the run does not have |
| POST | `/api/agents/chats` | A new authoring chat for an Agent, on its ref, replacing its last one (deleted unless a turn is still running on it). Body `{agent}`; blank makes a chat with no Agent yet, on the default ref |
| POST | `/api/agents/chats/{chat_id}/messages` | One authoring turn, SSE |
| POST | `/api/agents/chats/{chat_id}/stop` | Cancel the turn |

`chats` is reserved as an Agent name, because `/api/agents/chats` would otherwise be an Agent.

## MCP settings — `/api/mcp`

| Method | Path | Does |
|---|---|---|
| GET | `/api/mcp` | One ref's connection (`?ref=`, blank for the default's): endpoint URL, enabled flag, token, tool list, client configurations, and every ref's `connections`. A ref with none answers off with no token |
| POST | `/api/mcp/enabled` | Switch one ref's connection on or off. Body `{ref, enabled}`; on, for a ref with none, makes one with a fresh token. 404 for a ref the store does not have |
| POST | `/api/mcp/rotate` | Mint a new token for one connection. Body `{ref}`. 404 when the ref has no connection |

## Other

| Method | Path | Does |
|---|---|---|
| GET | `/` | The browser app. 503 if it has not been built |
| GET | `/api/healthz` | `{"ok": true}`. No token needed |
