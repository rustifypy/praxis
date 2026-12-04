import { Suspense, useCallback, useEffect, useRef, useState } from "react";

import * as api from "../api";
import { useDismiss } from "../hooks";
import type { AgentEvent, AgentGraph, RunDetail, RunSummary } from "../types";

import { Button } from "./Button";
import { Confirm } from "./Confirm";
import { Empty } from "./Empty";
import { PhaseSection, RunHead, RunStory, groupByPhase } from "./RunStory";
import { runState } from "./Status";
import { lazyPart } from "./Stale";

const AgentCanvas = lazyPart(() => import("./AgentCanvas").then((m) => m.default));

/**
 * What is on screen is read from `run.json`/`events.jsonl`, polled while a run goes, not
 * streamed. The stream is kept only for approvals, which are stored nowhere, and to know when
 * the advance ended.
 *
 * A run is shown two ways over the same state: on the canvas — the Build canvas, read-only, each
 * block saying how it went, with the selected phase told in full beneath — or as the story, every
 * phase in order. The canvas is the agent as it is now, so a run that ran an earlier order of
 * phases is shown only as its story, which is drawn from the run's own record.
 */

const POLL_MS = 2000;

export function AgentRuns({
  agent,
  runnable,
  graph,
  onChanged,
}: {
  agent: string;
  runnable: boolean;
  graph: AgentGraph;
  /** A run began, moved or went: whether Build may change the order depends on it. */
  onChanged: () => void;
}) {
  const [view, setView] = useState<"canvas" | "story">("canvas");
  // The phase shown under the canvas. Empty follows the run: where it is, or where it stopped.
  const [picked, setPicked] = useState("");
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [openId, setOpenId] = useState<string>("");
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [asking, setAsking] = useState<{ script: string } | null>(null);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [starting, setStarting] = useState(false);
  const abort = useRef<AbortController | null>(null);

  const refreshRuns = useCallback(async () => {
    try {
      setRuns(await api.listRuns(agent));
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  }, [agent, onChanged]);

  const reload = useCallback(
    async (id: string) => {
      const [found, logged] = await Promise.all([
        api.runDetail(agent, id),
        api.runEvents(agent, id),
      ]);
      setDetail(found);
      setEvents(logged);
    },
    [agent],
  );

  const openRun = useCallback(
    async (id: string) => {
      if (id !== openId) setPicked("");
      setOpenId(id);
      setAsking(null);
      setError("");
      try {
        await reload(id);
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [reload, openId],
  );

  useEffect(() => {
    setOpenId("");
    setDetail(null);
    setEvents([]);
    void refreshRuns();
  }, [agent, refreshRuns]);

  // The newest run is open whenever none is: the list is newest first, and it is the one
  // someone opening the Run tab has come to see.
  useEffect(() => {
    if (!openId && runs.length) void openRun(runs[0].id);
  }, [openId, runs, openRun]);

  // The stream does not say which phase an event belongs to; the files do.
  useEffect(() => {
    if (!busy || !openId) return;
    const timer = setInterval(() => {
      reload(openId).catch(() => {});
      void refreshRuns();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [busy, openId, reload, refreshRuns]);

  const start = async () => {
    setError("");
    try {
      const made = await api.beginRun(agent, brief);
      setBrief("");
      setStarting(false);
      await refreshRuns();
      await openRun(made.run_id);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const advance = async () => {
    if (!openId || busy) return;
    setBusy(true);
    setError("");
    setPicked("");
    const controller = new AbortController();
    abort.current = controller;
    try {
      for await (const event of api.advanceRun(agent, openId, controller.signal)) {
        // Approvals are never stored; the step ending retires one.
        if (event.type === "approval") setAsking({ script: String(event.data.script ?? "") });
        if (event.type === "tool_end" && event.data.tool === "run_python") setAsking(null);
      }
    } catch (e) {
      if (!controller.signal.aborted) setError((e as Error).message);
    } finally {
      setBusy(false);
      setAsking(null);
      abort.current = null;
      await openRun(openId);
      await refreshRuns();
    }
  };

  // Ask the server so the phase records the stop; cut the connection only if nothing listened.
  const stop = async () => {
    const said = openId ? await api.stopRun(agent, openId) : { stopped: false };
    if (!said.stopped) {
      abort.current?.abort();
      setBusy(false);
    }
  };

  const rerun = async (dirName: string) => {
    if (!detail) return;
    try {
      await api.rerunPhase(agent, detail.id, dirName);
      await openRun(detail.id);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const remove = async () => {
    if (!detail) return;
    setDeleting(false);
    try {
      await api.deleteRun(agent, detail.id);
      setOpenId("");
      setDetail(null);
      setEvents([]);
      await refreshRuns();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const name = (dir: string) =>
    detail?.phases.find((phase) => phase.dir_name === dir)?.plan?.title || dir;
  // "Continue" only past a Gate; a new run is paused too, and a dead stream says running.
  const action = !detail
    ? ""
    : detail.status === "paused" && detail.waiting === "gate"
      ? `Continue to ${name(detail.current)}`
      : detail.status === "paused" || detail.status === "running"
        ? `Run ${name(detail.current)}`
        : "";

  // The canvas is the agent now; a run fixed its phases when it began.
  const sameOrder =
    detail !== null &&
    detail.phases.map((phase) => phase.dir_name).join() === graph.phases.map((b) => b.id).join();
  // Followed when nothing is picked: the phase running, then one that failed, then the one paused
  // for review (the phase before `current`), then the first.
  const at = detail ? detail.phases.findIndex((phase) => phase.dir_name === detail.current) : -1;
  const shown =
    detail?.phases.find((phase) => phase.dir_name === picked) ??
    (busy ? detail?.phases[at] : undefined) ??
    detail?.phases.find((phase) => phase.status === "failed") ??
    (detail?.waiting === "gate" && at > 0 ? detail.phases[at - 1] : undefined) ??
    detail?.phases[Math.max(at, 0)];

  return (
    <div className="agent-runs">
      {/* Sticky: a long story scrolled it away, and it is how you get to another run. Runs are
          picked here rather than from a third column beside the agents list, which left the run
          itself the narrowest thing on the page. */}
      <div className="run-bar">
        {runs.length > 0 && (
          <select
            className="field run-picker"
            aria-label="Run"
            value={openId}
            onChange={(e) => void openRun(e.target.value)}
          >
            {runs.map((run) => (
              <option key={run.id} value={run.id}>
                {started(run.started_at)} — {runState(run).word}
              </option>
            ))}
          </select>
        )}
        {detail && (
          <div className="segmented" role="group" aria-label="Show the run">
            <button className={view === "canvas" ? "on" : ""} onClick={() => setView("canvas")}>
              Canvas
            </button>
            <button className={view === "story" ? "on" : ""} onClick={() => setView("story")}>
              Story
            </button>
          </div>
        )}
        <span className="story-spacer" />
        <Button
          variant={runs.length ? "default" : "primary"}
          disabled={!runnable}
          title={
            runnable ? undefined : "This agent is not ready to run. Build lists what is missing."
          }
          onClick={() => setStarting(true)}
        >
          New run
        </Button>
      </div>

      <div className="agent-runs-main">
        {error && <div className="editor-note bad">{error}</div>}
        {!detail ? (
          runs.length === 0 && (
            <Empty
              title="No runs yet"
              action={
                runnable ? (
                  <Button variant="primary" onClick={() => setStarting(true)}>
                    New run
                  </Button>
                ) : undefined
              }
            >
              {runnable
                ? "A run takes a brief and works through the phases in order. Each phase appears here as it runs, with what it read, what it did and what it wrote."
                : "This agent is not ready to run yet. Build lists what is missing."}
            </Empty>
          )
        ) : (
          <>
            {view === "canvas" && !sameOrder && (
              <p className="editor-note">
                This run ran an earlier order of phases (
                {detail.phases.map((p) => p.dir_name).join(", ")}), so it is told as its story — the
                canvas draws the agent as it is now.
              </p>
            )}
            {view === "canvas" && sameOrder && shown ? (
              <div className="run-board">
                <header className="story-head">
                  <RunHead
                    detail={detail}
                    busy={busy}
                    action={action}
                    onAdvance={() => void advance()}
                    onStop={() => void stop()}
                    onDelete={() => setDeleting(true)}
                  />
                </header>
                <div className="run-canvas">
                  <Suspense fallback={<Empty>Loading the canvas…</Empty>}>
                    <AgentCanvas
                      graph={graph}
                      selected={shown.dir_name}
                      onSelect={(id) => {
                        if (detail.phases.some((phase) => phase.dir_name === id)) setPicked(id);
                      }}
                      run={{ detail, busy }}
                    />
                  </Suspense>
                </div>
                <PhaseSection
                  agent={agent}
                  runId={detail.id}
                  number={detail.phases.indexOf(shown) + 1}
                  phase={shown}
                  events={groupByPhase(events, detail.phases).get(shown.dir_name) ?? []}
                  editable={detail.editable === shown.dir_name}
                  live={busy && detail.current === shown.dir_name}
                  asking={busy && detail.current === shown.dir_name ? asking : null}
                  busy={busy}
                  onRerun={() => void rerun(shown.dir_name)}
                  onSaved={() => void openRun(detail.id)}
                />
              </div>
            ) : (
              <RunStory
                agent={agent}
                detail={detail}
                events={events}
                busy={busy}
                asking={asking}
                action={action}
                onAdvance={() => void advance()}
                onStop={() => void stop()}
                onRerun={(dirName) => void rerun(dirName)}
                onSaved={() => void openRun(detail.id)}
                onDelete={() => setDeleting(true)}
              />
            )}
          </>
        )}
        {starting && (
          <NewRun
            brief={brief}
            onBrief={setBrief}
            error={error}
            onCancel={() => setStarting(false)}
            onStart={() => void start()}
          />
        )}
        {deleting && detail && (
          <Confirm
            word="delete"
            title="Delete this run?"
            confirmLabel="Delete run"
            onCancel={() => setDeleting(false)}
            onConfirm={() => void remove()}
          >
            <p>
              The run from {started(detail.started_at)} and everything it produced — every phase's
              outputs, its log and its scripts — are removed from <code>runs/{detail.id}</code>.
              This cannot be undone. The agent itself and its other runs are not touched.
            </p>
          </Confirm>
        )}
      </div>
    </div>
  );
}

function started(seconds: number): string {
  return new Date(seconds * 1000).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** The brief, asked for in a sheet: starting a run is an occasion, not a field always on screen. */
function NewRun({
  brief,
  onBrief,
  error,
  onCancel,
  onStart,
}: {
  brief: string;
  onBrief: (brief: string) => void;
  error: string;
  onCancel: () => void;
  onStart: () => void;
}) {
  const ref = useDismiss<HTMLFormElement>(true, onCancel);
  return (
    <div className="modal-scrim">
      <form
        className="modal"
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label="New run"
        onSubmit={(e) => {
          e.preventDefault();
          onStart();
        }}
      >
        <h2>New run</h2>
        <label>
          Brief
          <textarea
            className="field"
            rows={4}
            autoFocus
            value={brief}
            placeholder="What is this run for? e.g. focus on the EU region"
            onChange={(e) => onBrief(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) onStart();
            }}
          />
        </label>
        <p className="muted">
          Every phase that reads <code>brief.md</code> gets this. It can be empty: the phases then
          do what they always do.
        </p>
        {error && <p className="banner bad">{error}</p>}
        <footer>
          <Button onClick={onCancel}>Cancel</Button>
          <Button type="submit" variant="primary">
            Start the run
          </Button>
        </footer>
      </form>
    </div>
  );
}
