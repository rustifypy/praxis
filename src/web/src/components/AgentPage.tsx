import { Suspense, lazy, useCallback, useEffect, useState } from "react";

import * as api from "../api";
import type { AgentDetail } from "../types";

import { Badge } from "./Badge";
import { Button } from "./Button";
import { Empty } from "./Empty";
import { AgentChat } from "./AgentChat";
import { AgentFiles } from "./AgentFiles";
import { AgentRuns } from "./AgentRuns";

const CodeEditor = lazy(() => import("./CodeEditor"));

/**
 * One agent, as Edit and Runs tabs. Whether it runs comes from the server (`contract.load`) and
 * is never recomputed here.
 */
export function AgentPage({
  agent,
  onListed,
}: {
  agent: string;
  /** The sidebar shows this agent's phase count and whether it runs, so it reloads with this. */
  onListed: () => void;
}) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [tab, setTab] = useState<"edit" | "runs">("edit");
  const [openPath, setOpenPath] = useState("");
  const [text, setText] = useState("");
  const [savedText, setSavedText] = useState("");
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    try {
      setDetail(await api.agentDetail(agent));
      setError("");
      onListed();
    } catch (e) {
      setError((e as Error).message);
    }
  }, [agent, onListed]);

  useEffect(() => {
    setOpenPath("");
    setText("");
    setSavedText("");
    void reload();
  }, [agent, reload]);

  const open = async (path: string) => {
    setOpenPath(path);
    try {
      const body = await api.agentFile(agent, path);
      setText(body);
      setSavedText(body);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const save = async () => {
    try {
      const written = await api.writeAgentFile(agent, openPath, text);
      setSavedText(text);
      // The write always lands; `ok` says whether the agent still runs.
      setError(written.ok ? "" : written.errors.join("\n"));
      await reload();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  if (!detail) {
    return (
      <div className="agent-page">
        <Empty>{error || "Loading…"}</Empty>
      </div>
    );
  }

  return (
    <div className="agent-page">
      <header className="agent-head">
        <div className="agent-title">
          <h2>{detail.title || detail.name}</h2>
          <Badge>{detail.phases.length === 1 ? "1 phase" : `${detail.phases.length} phases`}</Badge>
          {detail.ok ? (
            <span className="agent-ok">runs</span>
          ) : (
            <span className="agent-warn">will not run</span>
          )}
        </div>
        {detail.description && <p className="agent-desc">{detail.description}</p>}
        <div className="segmented agent-tabs" role="group" aria-label="What to show">
          <button className={tab === "edit" ? "on" : ""} onClick={() => setTab("edit")}>
            Edit
          </button>
          <button className={tab === "runs" ? "on" : ""} onClick={() => setTab("runs")}>
            Runs
          </button>
        </div>
      </header>

      {/* Verbatim from the server; the authoring agent sees the same lines. */}
      {detail.errors.length > 0 && (
        <ul className="agent-problems">
          {detail.errors.map((line) => (
            <li key={line} className="bad">
              {line}
            </li>
          ))}
        </ul>
      )}
      {detail.warnings.length > 0 && (
        <ul className="agent-problems">
          {detail.warnings.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {tab === "edit" ? (
        <div className="agent-edit">
          <AgentFiles
            files={detail.files}
            open={openPath}
            unsaved={new Set(text !== savedText && openPath ? [openPath] : [])}
            onOpen={(path) => void open(path)}
          />

          <div className="agent-editor">
            {openPath ? (
              <>
                <div className="agent-file-head">
                  <strong>{openPath}</strong>
                  <Button
                    variant="primary"
                    onClick={() => void save()}
                    disabled={text === savedText}
                  >
                    {text === savedText ? "Saved" : "Save"}
                  </Button>
                </div>
                <Suspense fallback={<p className="muted editor-blank">Loading the editor…</p>}>
                  <CodeEditor
                    path={openPath}
                    value={text}
                    original={null}
                    readOnly={false}
                    onChange={setText}
                    onReviewed={() => {}}
                    onSave={() => {
                      if (text !== savedText) void save();
                    }}
                  />
                </Suspense>
              </>
            ) : (
              <Empty>
                Pick a file, or ask on the right. A phase is two files: `phase.yml` for what it
                reads and writes, `CONTEXT.md` for what it does.
              </Empty>
            )}
            {error && <div className="editor-note bad">{error}</div>}
          </div>

          <AgentChat agent={agent} onChanged={() => void reload()} />
        </div>
      ) : (
        <AgentRuns agent={agent} runnable={detail.ok} />
      )}
    </div>
  );
}
