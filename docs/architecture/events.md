# Events and the transcript

**One flat event stream is the contract between agent and browser.** Two invariants:

- **The event log is the transcript.** Session provenance is rebuilt from it
  (`llm_turn.session.replay`), so nothing lives only in memory.
- **Tools author their own events** through `llm_turn/tools/trace.py` — one `start`/`end` pair,
  plus `ask` for a question mid-step — so a gate rejection reaches the browser with its reasons.

## The event

`core/events.py`:

```python
class Event(BaseModel):
    type: EventType  # see below
    data: dict = {}
    parent_id: str | None = None
    depth: int = 0
    id: str  # uuid4 hex
```

| Type | `data` | Stored? |
|---|---|---|
| `user` | `{text, files}` | yes |
| `thinking`, `text` | live: `{delta}`; stored: `{text}` (the whole block) | yes |
| `tool_start` | `{tool, label, …}` | yes |
| `tool_end` | `{tool, ok, …}` — errors, warnings, query, sql, rows_total, columns, result_id, chart, preview, lookup, … | yes |
| `output` | `{tool, delta}` — a running script's stdout | **no** — the whole of it lands trimmed on `tool_end` |
| `approval` | `{call, tool, label, script}` for a script — the one event with a body — or `{call, tool, label, question}` for a cross-warehouse lookup | **no** — the step it allowed records the answer |
| `proposal` | `{path, text, ref}` — an editor change | yes |
| `compacted` | `{before, after}` | yes |
| `error` | `{message}` | yes |
| `done` | `{turn_id}` | yes |

Each toolset declares the extra keys its events may carry (`EVENT_KEYS`), and a test holds them.
Agent `extract` events carry no `preview` and no `chart`, so no rows reach a run's log.

## Transport

Server-sent events: `data: {json}\n\n` frames, `text/event-stream`, `Cache-Control: no-cache`,
`X-Accel-Buffering: no`. Every turn stream is a **POST**, so the browser reads it with `fetch`,
not `EventSource`. Closing the connection sets the turn's cancel flag.

## Shared seams

All three agents — question chat, model editor, agent chat — share `run_turn`, `api.streamTurn`,
`events.applyEvent`, `Transcript.tsx`, `Approval.tsx`, and `ChatPanel.tsx` with its `useTurn`. A
second copy would drift and drop something. A chat differs only in what it is handed: where a
turn streams, the suggestions, whether files attach. Only the question chat keeps a history list;
the model editor's and an agent's chats start empty on every visit and make their chat on the
first message.

An Agent run shares `run_turn` (with its own sink and checkpointer thread), `api.streamTurn` and
`Approval`, but **not** `Transcript`: a run answers in its files, and `RunStory.tsx` renders it
Phase by Phase from `run.json` and `events.jsonl`, taking only the approval from the live stream.
The Run tab's canvas reuses its `RunHead` and `PhaseSection` rather than a copy of either.

## Where events are kept

- Chats: the `events` table in `praxis.db`, with `turn_id` and `seq`.
- Agent runs: `runs/<id>/events.jsonl`, the same shape plus `at`, filed under the Phase's folder
  name.

## The model build's stream

A model build or a warehouse's removal is a job, not a chat turn, and it streams its own lines
rather than events. `core.jobs.Runner` runs one job at a time under a machine-wide lock, keeps
its last 400 lines, and serves them at `GET /api/onboarding/pipeline/job/stream`: a watcher that
connects mid-job gets the buffer first, then each line as it is emitted, and the stream closes
after `job_end`. `GET /api/onboarding/pipeline/job` returns the same buffer once.

A line is `{type, data, seq, at}`, with `seq` counting up within the process and `at` in epoch
seconds.

| `type` | `data` | When |
|---|---|---|
| `job_start` | `steps` | The job begins, naming the stages it will run |
| `step_start` | `step` | A stage (`read`, `cubes`, `describe`, `views`, or `remove`) begins |
| `progress` | `step`, then `message`, or `done` and `total` (with `table` while describing) | The stage reports where it is: *introspecting*, *installing 13 cubes*, table 4 of 13 |
| `step_end` | `step`, `ok`, then `summary`, `notes` and `errors`, or `error` when it failed | The stage finished. `errors` maps a member to the problem Cube reported with it; a member left out that way does not fail the step |
| `job_end` | `error`, `cancelled` | The job finished, failed or was cancelled; nothing follows |

`JobProgress.tsx` draws each stage from its `step_start` and `step_end`, and the latest
`progress` line under the running one. Nothing about a build is stored as an event: what the
next stage needs is written onto the warehouse's row, and a page opened after the job ended reads
that row instead.
