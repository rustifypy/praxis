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
import { agentState, StatusBadge } from "./Status";
import { StructureSheet } from "./StructureSheet";
import { lazyPart } from "./Stale";

const AgentCanvas = lazyPart(() => import("./AgentCanvas").then((m) => m.default));
const CodeEditor = lazyPart(() => import("./CodeEditor").then((m) => m.default));

/**
 * One agent, as Build and Run tabs. Whether it runs comes from the server (`contract.load`) and
 * is never recomputed here.
 *
 * Build is the canvas, with the selected block beside it; the files it is drawn from are one
 * toggle away, because until the canvas edits blocks itself they are how a block is changed.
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
  const [side, setSide] = useState<"block" | "chat">("block");
  // Folded at first, so an agent opens on its whole graph; picking a block unfolds it.
  const [panel, setPanel] = useState(false);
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
  const shown =
    graph &&
    ([
      graph.brief.id,
      ...graph.phases.map((b) => b.id),
      ...graph.references.map((b) => b.id),
    ].includes(selected)
      ? selected
      : (graph.phases.find((b) => b.errors.length)?.id ?? graph.phases[0]?.id ?? "brief"));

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

  /** A connector drawn on the canvas. The brief and a reference are one input each; a phase that
   *  writes one file needs no question, and one that writes several asks which in the panel. */
  const connect = (source: string, target: string) => {
    setSelected(target);
    setSide("block");
    setPending(null);
    if (source === "brief") return void revise(target, { connect: [{ working: "brief.md" }] });
    if (source.startsWith("ref:")) {
      return void revise(target, { connect: [{ reference: source.slice(4) }] });
    }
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
          : `${source} declares no outputs yet — add one on it first.`,
      );
      return;
    }
    setPending({ source, target });
  };

  /** After an insert, move or delete: follow the block and the open file to their new folders. */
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
    if (openPath.startsWith("phases/") && dir === proposal.deleted) {
      setOpenPath("");
      setText("");
      setSavedText("");
      return;
    }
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
        }
      />

      {/* Verbatim from the server. A block's own lines are on the block and in the panel beside
          it; what is left here is about the agent as a whole, plus where the rest are. */}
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
        <div className={panel ? "agent-build" : "agent-build folded"}>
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
              {!panel && (
                <Button size="sm" variant="subtle" onClick={() => setPanel(true)}>
                  <Icon name="chevron-left" /> Show panel
                </Button>
              )}
            </div>
            {view === "canvas" ? (
              <Suspense fallback={<Empty>Loading the canvas…</Empty>}>
                <AgentCanvas
                  graph={detail.graph}
                  selected={shown ?? ""}
                  onSelect={(id) => {
                    if (id !== shown) {
                      setPending(null);
                      setNotice("");
                    }
                    setSelected(id);
                    setSide("block");
                    setPanel(true);
                  }}
                  onConnect={connect}
                  onMove={(phase, at) => setReshaping({ op: "move", phase, at })}
                  onInsert={insertAt}
                />
              </Suspense>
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

          {/* Hidden, not unmounted, so a chat mid-answer survives the panel being folded. */}
          <aside className="agent-side" hidden={!panel}>
            <div className="agent-side-tabs" role="tablist" aria-label="Panel">
              <button
                role="tab"
                aria-selected={side === "block"}
                className={side === "block" ? "on" : ""}
                onClick={() => setSide("block")}
              >
                Block
              </button>
              <button
                role="tab"
                aria-selected={side === "chat"}
                className={side === "chat" ? "on" : ""}
                onClick={() => setSide("chat")}
              >
                Chat
              </button>
              <IconButton
                name="chevron-right"
                size="sm"
                className="agent-side-fold"
                label="Hide the panel"
                onClick={() => setPanel(false)}
              />
            </div>
            {/* Mounted in both tabs so a chat mid-answer is not cut off by looking at a block. */}
            <div className="agent-side-body" hidden={side !== "block"}>
              <AgentInspector
                key={shown}
                graph={detail.graph}
                selected={shown ?? ""}
                pending={pending}
                notice={notice}
                busy={busy}
                onOpen={(path) => void open(path)}
                onChange={revise}
                onCancelPending={() => setPending(null)}
                onRestructure={setReshaping}
              />
            </div>
            <div className="agent-side-body" hidden={side !== "chat"}>
              <AgentChat agent={agent} onChanged={() => void reload()} />
            </div>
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
