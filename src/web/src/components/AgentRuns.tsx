import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "../api";
import type { AgentEvent, RunDetail, RunSummary } from "../types";

import { Button } from "./Button";
import { Confirm } from "./Confirm";
import { Empty } from "./Empty";
import { RunStory } from "./RunStory";

/**
 * What is on screen is read from `run.json`/`events.jsonl`, polled while a run goes, not
 * streamed. The stream is kept only for approvals, which are stored nowhere, and to know when
 * the advance ended.
 */

const POLL_MS = 2000;

export function AgentRuns({ agent, runnable }: { agent: string; runnable: boolean }) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [openId, setOpenId] = useState<string>("");
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [asking, setAsking] = useState<{ script: string } | null>(null);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const abort = useRef<AbortController | null>(null);

  const refreshRuns = useCallback(async () => {
    try {
      setRuns(await api.listRuns(agent));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [agent]);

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
      setOpenId(id);
      setAsking(null);
      setError("");
      try {
        await reload(id);
      } catch (e) {
        setError((e as Error).message);
      }
    },
    [reload],
  );

  useEffect(() => {
    setOpenId("");
    setDetail(null);
    setEvents([]);
    void refreshRuns();
  }, [agent, refreshRuns]);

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

  return (
    <div className="agent-runs">
      <div className="agent-runs-side">
        <div className="agent-start">
          <label htmlFor="agent-brief">Brief</label>
          <textarea
            id="agent-brief"
            rows={3}
            value={brief}
            placeholder="What is this run for? e.g. focus on the EU region"
            onChange={(e) => setBrief(e.target.value)}
            disabled={!runnable}
          />
          <Button variant="primary" onClick={() => void start()} disabled={!runnable}>
            Start a run
          </Button>
          {!runnable && (
            <p className="tree-blurb">
              This agent will not run yet. The Edit tab says what is missing.
            </p>
          )}
        </div>

        <ul className="nav-list">
          {runs.map((run) => (
            <li key={run.id}>
              <button
                className={`nav-row ${openId === run.id ? "active" : ""}`}
                onClick={() => void openRun(run.id)}
              >
                <span className="nav-row-name">{started(run.started_at)}</span>
                <span className="nav-row-sub">
                  {run.status === "paused" && run.waiting === "gate"
                    ? "waiting for review"
                    : run.status}
                  {" · "}
                  {run.id.slice(-6)}
                </span>
              </button>
            </li>
          ))}
          {runs.length === 0 && (
            <li>
              <Empty tight>No runs yet.</Empty>
            </li>
          )}
        </ul>
      </div>

      <div className="agent-runs-main">
        {error && <div className="editor-note bad">{error}</div>}
        {!detail ? (
          <Empty>
            {runs.length ? "Pick a run on the left." : "Start a run to see it step through."}
          </Empty>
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
