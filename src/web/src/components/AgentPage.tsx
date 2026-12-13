import { Suspense, useCallback, useEffect, useState } from "react";

import * as api from "../api";
import type { AgentDetail, PhaseChange, Proposal, Restructure } from "../types";

import { AgentChat } from "./AgentChat";
import { AgentFiles } from "./AgentFiles";
import { AgentInspector, type Pending } from "./AgentInspector";
import { AgentRuns } from "./AgentRuns";
import { Button, IconButton } from "./Button";
import { Empty } from "./Empty";
import { Failure } from "./Failure";
import { Icon } from "./Icon";
import { PageHeader } from "./PageHeader";
import { RefChoice } from "./RefChoice";
import { agentState, StatusBadge } from "./Status";
import { StructureSheet } from "./StructureSheet";
import { lazyPart } from "./Stale";

const AgentCanvas = lazyPart(() => import("./AgentCanvas").then((m) => m.default));
const CodeEditor = lazyPart(() => import("./CodeEditor").then((m) => m.default));

/**
 * One agent, as Build and Run tabs. Whether it runs comes from the server (`contract.load`) and
 * is never recomputed here.
 *
 * Build is the canvas, with the selected block beside it and the agent chat a tab away; the files
 * it is drawn from are one toggle away, for whoever would rather edit them by hand.
 */
export function AgentPage({
  agent,
  onListed,
  onBack,
}: {
  agent: string;
  /** The grid shows this agent's phase count and whether it runs, so it reloads with this. */
  onListed: () => void;
  /** To the grid of agents: there is no list beside an agent, so this is how to change one. */
  onBack: () => void;
}) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [tab, setTab] = useState<"build" | "runs">("build");
  const [view, setView] = useState<"canvas" | "files">("canvas");
  // The chat is docked beside whichever view is showing; folding it gives the canvas the width.
  const [chatOpen, setChatOpen] = useState(true);
  const [selected, setSelected] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [reshaping, setReshaping] = useState<Restructure | null>(null);
  const [openPath, setOpenPath] = useState("");
  const [text, setText] = useState("");
  const [savedText, setSavedText] = useState("");
  const [error, setError] = useState("");

  // Stable, because the canvas lays itself out again whenever this changes.
  const insertAt = useCallback((at: number) => setReshaping({ op: "insert", at }), []);

  // For the Run tab, which polls: a failed read there is its own to show, not this page's.
  const reloadQuietly = useCallback(() => {
    api.agentDetail(agent).then(setDetail, () => {});
  }, [agent]);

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
    setSelected("");
    setPending(null);
    setNotice("");
    void reload();
  }, [agent, reload]);

  // A broken block first, since that is what someone opening it needs to see; then the first.
  // Kept when it still exists, so a reload after a save leaves the selection where it was.
  const graph = detail?.graph;
  // Only a block someone picked: the inspector is a card over the canvas, so it opens on a click.
  const shown = graph?.phases.some((b) => b.id === selected) ? selected : "";

  const open = async (path: string) => {
    setView("files");
    setOpenPath(path);
    try {
      const body = await api.agentFile(agent, path);
      setText(body);
      setSavedText(body);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  /** One canvas edit. True when it landed; a refusal is left in `notice`, in the server's words. */
  const revise = async (phase: string, change: PhaseChange): Promise<boolean> => {
    setBusy(true);
    setNotice("");
    try {
      await api.revisePhase(agent, phase, change);
      await reload();
      // The file just changed under the editor. Reload it when nothing is typed there; otherwise
      // say so rather than overwrite either version.
      const path = `phases/${phase}/phase.yml`;
      if (openPath === path) {
        if (text === savedText) {
          const body = await api.agentFile(agent, path);
          setText(body);
          setSavedText(body);
        } else {
          setError(`${path} was changed on the canvas; your unsaved edit is against the old copy.`);
        }
      }
      return true;
    } catch (e) {
      setNotice((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  /** A connector drawn on the canvas, from one phase to a later one. A phase that writes one file
   *  needs no question, and one that writes several asks which in the panel. */
  const connect = (source: string, target: string) => {
    setSelected(target);
    setPending(null);
    setNotice("");
    const from = detail?.graph.phases.find((block) => block.id === source);
    const unread = (from?.outputs ?? []).filter(
      (output) =>
        !detail?.graph.edges.some(
          (edge) => edge.source === source && edge.target === target && edge.file === output.file,
        ),
    );
    if (unread.length === 1) {
      return void revise(target, { connect: [{ working: `${source}/output/${unread[0].file}` }] });
    }
    if (unread.length === 0) {
      setNotice(
        from?.outputs?.length
          ? `${target} already reads every file ${source} writes.`
          : `${source} declares no outputs yet — ask in Chat to add one.`,
      );
      return;
    }
    setPending({ source, target });
  };

  /** After an insert or move: follow the block and the open file to their new folders. */
  const reshaped = async (proposal: Proposal) => {
    setReshaping(null);
    setPending(null);
    setNotice("");
    const renamed = new Map(proposal.renames.map((rename) => [rename.old, rename.new]));
    // The block acted on stays selected: the new one, or the moved one under its new folder.
    const followed = proposal.created || (reshaping?.op === "move" ? reshaping.phase : selected);
    if (followed) setSelected(renamed.get(followed ?? "") ?? followed ?? "");
    await reload();
    if (!openPath) return;
    const [, dir, ...rest] = openPath.split("/");
    // The sheet refuses while this file has unsaved changes, so re-reading loses nothing.
    const path =
      openPath.startsWith("phases/") && renamed.has(dir)
        ? ["phases", renamed.get(dir), ...rest].join("/")
        : openPath;
    if (path !== openPath || proposal.rewritten.includes(openPath)) {
      setOpenPath(path);
      try {
        const body = await api.agentFile(agent, path);
        setText(body);
        setSavedText(body);
      } catch (e) {
        setError((e as Error).message);
      }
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
        {error ? (
          <div className="page-body">
            <Button variant="link" onClick={onBack}>
              All agents
            </Button>
            <Failure what={`the agent ${agent}`} error={error} onRetry={() => void reload()} />
          </div>
        ) : (
          <Empty>Loading…</Empty>
        )}
      </div>
    );
  }

  const blockProblems = detail.graph.phases.filter((block) => block.errors.length).length;

  return (
    <div className="agent-page">
      <PageHeader
        lead={<IconButton name="arrow-left" label="All agents" onClick={onBack} />}
        title={detail.title || detail.name}
        status={
          <StatusBadge
            state={agentState(detail.ok)}
            title={detail.ok ? undefined : "What is missing is listed under the header."}
          />
        }
        // One line, description included: every line of header is a line the canvas loses.
        meta={
          <span className="agent-meta" title={detail.description || undefined}>
            {detail.phases.length === 1 ? "1 phase" : `${detail.phases.length} phases`}
            {detail.description && ` · ${detail.description}`}
          </span>
        }
        actions={
          <>
          {/* Always a label: an Agent stays on the ref it was made on, and the agent chat is
              where its files change. A choice only once that ref was deleted. */}
          {detail.ref && (
            <RefChoice
              value={detail.ref}
              locked
              onChange={async (ref) => {
                await api.moveAgent(detail.name, ref);
                await reload();
              }}
            />
          )}
          <div className="segmented" role="tablist" aria-label="What to show">
            <button
              role="tab"
              aria-selected={tab === "build"}
              className={tab === "build" ? "on" : ""}
              onClick={() => setTab("build")}
            >
              Build
            </button>
            <button
              role="tab"
              aria-selected={tab === "runs"}
              className={tab === "runs" ? "on" : ""}
              onClick={() => setTab("runs")}
            >
              Run
            </button>
          </div>
          </>
        }
      />

      {/* Verbatim from the server. A block's own lines are on the block and on its card;
          what is left here is about the agent as a whole, plus where the rest are. */}
      {(detail.graph.errors.length > 0 || blockProblems > 0) && (
        <ul className="agent-problems">
          {detail.graph.errors.map((line) => (
            <li key={line} className="bad">
              {line}
            </li>
          ))}
          {blockProblems > 0 && (
            <li className="bad">
              {blockProblems === 1 ? "1 phase has" : `${blockProblems} phases have`} a problem —{" "}
              {tab === "build" ? (
                "marked in red on the canvas."
              ) : (
                <Button variant="link" onClick={() => setTab("build")}>
                  see it in Build
                </Button>
              )}
            </li>
          )}
        </ul>
      )}
      {detail.graph.warnings.length > 0 && (
        <ul className="agent-problems">
          {detail.graph.warnings.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {tab === "build" ? (
        <div className={chatOpen ? "agent-build" : "agent-build folded"}>
          <div className="agent-main">
            <div className="agent-view-bar">
              <div className="segmented" role="group" aria-label="Show">
                <button className={view === "canvas" ? "on" : ""} onClick={() => setView("canvas")}>
                  Canvas
                </button>
                <button className={view === "files" ? "on" : ""} onClick={() => setView("files")}>
                  Files
                </button>
              </div>
              {!chatOpen && (
                <Button size="sm" variant="subtle" onClick={() => setChatOpen(true)}>
                  <Icon name="chevron-left" /> Show the chat
                </Button>
              )}
            </div>
            {view === "canvas" ? (
              <div className="agent-canvas-area">
                <Suspense fallback={<Empty>Loading the canvas…</Empty>}>
                  <AgentCanvas
                    graph={detail.graph}
                    selected={shown}
                    onSelect={(id) => {
                      if (id !== shown) {
                        setPending(null);
                        setNotice("");
                      }
                      setSelected(id);
                    }}
                    onConnect={connect}
                    onMove={(phase, at) => setReshaping({ op: "move", phase, at })}
                    onInsert={insertAt}
                  />
                </Suspense>
                {shown && (
                  <aside className="agent-inspector-card" aria-label="Block">
                    <IconButton
                      name="close"
                      size="sm"
                      className="agent-inspector-close"
                      label="Close"
                      onClick={() => {
                        setSelected("");
                        setPending(null);
                        setNotice("");
                      }}
                    />
                    <AgentInspector
                      key={`${shown}:${pending?.source ?? ""}`}
                      graph={detail.graph}
                      selected={shown}
                      pending={pending}
                      notice={notice}
                      busy={busy}
                      onOpen={(path) => void open(path)}
                      onChange={revise}
                      onCancelPending={() => setPending(null)}
                    />
                  </aside>
                )}
              </div>
            ) : (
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
                      <Suspense
                        fallback={<p className="muted editor-blank">Loading the editor…</p>}
                      >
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
                      Pick a file, or ask on the right. A phase is two files: <code>phase.yml</code>{" "}
                      for what it reads and writes, <code>CONTEXT.md</code> for what it does.
                    </Empty>
                  )}
                  {error && <div className="editor-note bad">{error}</div>}
                </div>
              </div>
            )}
          </div>

          {/* Folded, not unmounted, so a chat mid-answer survives it; inert so nothing in it
              takes focus while it is out of view. */}
          <aside className="agent-side" inert={!chatOpen}>
            <AgentChat
              agent={agent}
              onChanged={() => void reload()}
              onFold={() => setChatOpen(false)}
            />
          </aside>
        </div>
      ) : (
        <AgentRuns
          agent={agent}
          runnable={detail.ok}
          graph={detail.graph}
          onChanged={reloadQuietly}
        />
      )}

      {reshaping && (
        <StructureSheet
          agent={agent}
          change={reshaping}
          graph={detail.graph}
          unsaved={text !== savedText ? openPath : ""}
          onCancel={() => setReshaping(null)}
          onApplied={(proposal) => void reshaped(proposal)}
        />
      )}
    </div>
  );
}
