import type { RunPhase, RunSummary } from "../types";

/**
 * One word for each state, and one way to draw it.
 *
 * The same run used to be "paused" in the list, "waiting for review" in its header and a pause
 * glyph in its story, and an Agent was "runs", "will not run" or "needs work" depending on where
 * you looked. Each state is named here once; every surface that shows a state asks this file.
 */
export type Tone = "default" | "accent" | "ok" | "bad" | "warn";
export interface State {
  word: string;
  tone: Tone;
}

export function runState(run: Pick<RunSummary, "status" | "waiting">): State {
  if (run.status === "paused" && run.waiting === "gate")
    return { word: "Waiting for review", tone: "warn" };
  return {
    running: { word: "Running", tone: "accent" as const },
    paused: { word: "Paused", tone: "default" as const },
    done: { word: "Done", tone: "ok" as const },
    failed: { word: "Failed", tone: "bad" as const },
  }[run.status];
}

export const PHASE_STATE: Record<RunPhase["status"], State> = {
  pending: { word: "Not started", tone: "default" },
  running: { word: "Running", tone: "accent" },
  done: { word: "Done", tone: "ok" },
  failed: { word: "Failed", tone: "bad" },
  stale: { word: "Stale", tone: "warn" },
};

/** Not an alarm: an Agent being built is normally not ready yet. */
export function agentState(ok: boolean): State {
  return ok ? { word: "Ready", tone: "ok" } : { word: "Not ready", tone: "warn" };
}

/** A state as a dot and a word. `quiet` drops the outline, for rows in a list. */
export function StatusBadge({
  state,
  quiet = false,
  title,
}: {
  state: State;
  quiet?: boolean;
  title?: string;
}) {
  return (
    <span className={`state state-${state.tone}${quiet ? " state-quiet" : ""}`} title={title}>
      <span className="state-dot" aria-hidden="true" />
      {state.word}
    </span>
  );
}
