import { Suspense, useCallback, useEffect, useRef, useState } from "react";

import * as api from "./api";
import { Button } from "./components/Button";
import { ChatHeader } from "./components/ChatHeader";
import { ChatNav } from "./components/ChatNav";
import { Composer } from "./components/Composer";
import type { ComposerHandle } from "./components/Composer";
import { DashboardGrid } from "./components/DashboardGrid";
import { NameDialog } from "./components/NameDialog";
import { AgentGrid, folderName } from "./components/AgentGrid";
import { Rail } from "./components/Rail";
import type { Mode } from "./components/Rail";
import { Transcript } from "./components/Transcript";
import { Welcome } from "./components/Welcome";
import { applyEvent, buildTranscript } from "./events";
import { useHash } from "./hooks";
import * as warehousesApi from "./warehouses";
import * as deploymentApi from "./deployment";
import type { DeploymentRow } from "./deployment";
import type { JobState } from "./warehouses";
import type { Chat, DashboardRow, AgentSummary, Item } from "./types";
import { lazyPart } from "./components/Stale";

// Chat is the landing page and ships in the entry chunk; every other page loads on first visit.
const WarehouseDrawer = lazyPart(() =>
  import("./components/WarehouseForm").then((m) => m.WarehouseDrawer),
);
const Dashboard = lazyPart(() => import("./components/Dashboard").then((m) => m.Dashboard));
const AgentPage = lazyPart(() => import("./components/AgentPage").then((m) => m.AgentPage));
const McpPage = lazyPart(() => import("./components/McpPage").then((m) => m.McpPage));
const Setup = lazyPart(() => import("./components/Setup").then((m) => m.Setup));
const DataPage = lazyPart(() =>
  import("./components/DataPage").then((m) => m.DataPage),
);

/** What the agent is doing right now, read off the tail of the transcript. */
function statusOf(items: Item[], busy: boolean): string {
  if (!busy) return "";
  const last = items[items.length - 1];
  if (last?.kind === "tool" && !last.end) return last.label || last.tool;
  if (last?.kind === "thinking" && last.live) return "Thinking";
  if (last?.kind === "answer" && last.live) return "Writing the answer";
  return "Working";
}

export default function App() {
  const [chats, setChats] = useState<Chat[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [busy, setBusy] = useState(false);
  const [turnStart, setTurnStart] = useState<number | undefined>();
  const [cubeUrl, setCubeUrl] = useState("");
  const [entities, setEntities] = useState<
    { name: string; view: boolean; members: number }[]
  >([]);
  const [fatal, setFatal] = useState<string | null>(null);
  // Without it, `source` being null on first paint flashes the setup wizard.
  const [booted, setBooted] = useState(false);

  // The hash is the only state: a mirrored React copy disagrees with it after a back button.
  const hash = useHash();
  const view: Mode = hash.startsWith("#data")
    ? "data"
    : hash.startsWith("#mcp")
      ? "mcp"
      : hash.startsWith("#agents")
        ? "agents"
        : hash.startsWith("#boards")
          ? "dashboards"
          : "chat";
  const openBoard = hash.startsWith("#boards/")
    ? decodeURIComponent(hash.slice("#boards/".length))
    : null;
  const openAgent = hash.startsWith("#agents/")
    ? decodeURIComponent(hash.slice("#agents/".length))
    : null;
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [dashboards, setDashboards] = useState<DashboardRow[]>([]);
  const [source, setSource] = useState<DeploymentRow | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  // Reported by `BuildModel`: the gap between stages is invisible from here.
  const [building, setBuilding] = useState(false);
  // A key: that warehouse is being edited. "": one is being added.
  const [drawer, setDrawer] = useState<string | null>(null);
  const editing = drawer ? source?.warehouses.find((w) => w.key === drawer) : undefined;

  const abort = useRef<AbortController | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<ComposerHandle>(null);
  // A ref so scrolling doesn't re-render the transcript; `tailing` mirrors it for drawing.
  const pinned = useRef(true);
  const [tailing, setTailing] = useState(true);

  const follow = useCallback(() => {
    pinned.current = true;
    setTailing(true);
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);

  const open = useCallback(async (id: string) => {
    abort.current?.abort();
    setActiveId(id);
    setBusy(false);
    pinned.current = true;
    setTailing(true);
    setItems(buildTranscript(await api.chatEvents(id)));
  }, []);

  // Why a list could not be read, so an empty list is never shown as "none yet".
  const [unlisted, setUnlisted] = useState<{ boards?: string; agents?: string }>({});
  const refreshDashboards = useCallback(async () => {
    try {
      setDashboards(await api.listDashboards());
      setUnlisted((was) => ({ ...was, boards: undefined }));
    } catch (err) {
      setUnlisted((was) => ({ ...was, boards: String(err) }));
    }
  }, []);

  const showBoards = useCallback(
    (id?: string) => {
      window.location.hash = id
        ? `#boards/${encodeURIComponent(id)}`
        : "#boards";
      void refreshDashboards();
    },
    [refreshDashboards],
  );

  const refreshAgents = useCallback(async () => {
    try {
      setAgents(await api.listAgents());
      setUnlisted((was) => ({ ...was, agents: undefined }));
    } catch (err) {
      setUnlisted((was) => ({ ...was, agents: String(err) }));
    }
  }, []);

  const showAgents = useCallback(
    (name?: string) => {
      window.location.hash = name ? `#agents/${encodeURIComponent(name)}` : "#agents";
      void refreshAgents();
    },
    [refreshAgents],
  );

  // A failure is shown on the page rather than in a browser alert, which blocks every tab.
  const [boardError, setBoardError] = useState("");
  const createBoard = useCallback(async () => {
    setBoardError("");
    try {
      const made = await api.createDashboard("New dashboard");
      await refreshDashboards();
      showBoards(made.id);
    } catch (err) {
      setBoardError(`Could not create a dashboard: ${err instanceof Error ? err.message : err}`);
    }
  }, [refreshDashboards, showBoards]);

  const createAgent = useCallback(
    async (name: string, title: string) => {
      await api.createAgent(name, title);
      await refreshAgents();
      showAgents(name);
    },
    [refreshAgents, showAgents],
  );
  const [namingAgent, setNamingAgent] = useState(false);

  const refreshSource = useCallback(async () => {
    const [connected, current] = await Promise.all([
      deploymentApi.deployment(),
      warehousesApi.job(),
    ]);
    setSource(connected);
    // The stream carries events; this only refreshes the header, keeping events received.
    setJob((prev) =>
      current.id === null
        ? null
        : prev?.id === current.id
          ? { ...prev, ...current }
          : current,
    );
    return connected;
  }, []);

  useEffect(() => {
    (async () => {
      try {
        await api.claimToken();
      } catch (err) {
        setFatal(String(err));
        setBooted(true);
        return;
      }
      // First and alongside the rest: until it answers, the chat header has nothing to say,
      // and a header that says "no database" while one is connected is worse than a pause.
      const connection = refreshSource().catch(() => {
        /* The panel reports why. */
      });
      try {
        const loaded = await api.listChats();
        setChats(loaded);
        if (loaded.length) await open(loaded[0].id);
        await refreshDashboards();
        await refreshAgents();
      } catch (err) {
        setFatal(String(err));
      }
      // Not fatal: it answers 503 until a deployment is configured.
      try {
        const served = await api.modelSummary();
        setCubeUrl(served.cube_url ?? "");
        setEntities(served.entities ?? []);
      } catch {
        /* `Welcome` renders without suggestions. */
      }
      await connection;
      // Even on failure, or the app sits on a blank screen.
      setBooted(true);
    })();
  }, [open, refreshSource, refreshDashboards, refreshAgents]);

  useEffect(() => {
    if (!job || job.done) return;
    return warehousesApi.watchJob((event) => {
      setJob((prev) => {
        if (!prev) return prev;
        // The buffer replay can repeat an event the snapshot already carried.
        if ((prev.events ?? []).some((seen) => seen.seq === event.seq))
          return prev;
        const next = { ...prev, events: [...(prev.events ?? []), event] };
        if (event.type === "job_end") {
          next.done = true;
          next.error = String(event.data.error ?? "");
        }
        return next;
      });
      if (event.type === "job_end") void refreshSource();
    });
  }, [job?.id, job?.done, refreshSource]);

  const showData = useCallback(() => {
    window.location.hash = "#data";
    void refreshSource();
  }, [refreshSource]);

  // Not scrollIntoView: a smooth scroll retriggered on every token judders.
  useEffect(() => {
    const el = scroller.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [items]);

  const create = useCallback(async () => {
    const chat = await api.createChat();
    setChats((prev) => [chat, ...prev]);
    setActiveId(chat.id);
    setItems([]);
    window.location.hash = "";
  }, []);

  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        void create();
      }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [create]);

  const send = async (question: string, files: string[]) => {
    if (!activeId) return;
    const controller = new AbortController();
    abort.current = controller;
    setBusy(true);
    setTurnStart(Date.now());
    follow();

    try {
      for await (const event of api.sendMessage(
        activeId,
        question,
        files,
        controller.signal,
      )) {
        setItems((prev) => applyEvent(prev, event));
      }
    } catch (err) {
      // An aborted fetch is the stop button working, not a failure.
      if (!controller.signal.aborted) {
        setItems((prev) => [...prev, { kind: "error", message: String(err) }]);
      }
    } finally {
      setBusy(false);
      setTurnStart(undefined);
      setChats(await api.listChats());
    }
  };

  const stop = async () => {
    if (activeId) await api.stopChat(activeId);
    abort.current?.abort();
    setBusy(false);
  };

  const remove = async (id: string) => {
    await api.deleteChat(id);
    const remaining = chats.filter((c) => c.id !== id);
    setChats(remaining);
    if (id === activeId) {
      setActiveId(null);
      setItems([]);
      if (remaining.length) await open(remaining[0].id);
    }
  };

  const rename = async (id: string, title: string) => {
    await api.renameChat(id, title);
    setChats((prev) => prev.map((c) => (c.id === id ? { ...c, title } : c)));
  };

  if (fatal) {
    return (
      <div className="fatal">
        <h1>Cannot reach the Praxis server</h1>
        <p>{fatal}</p>
        <p>
          Open the URL printed by <code>praxis</code>, token included.
        </p>
      </div>
    );
  }

  // Setup owns the whole screen, rail included, since no other mode works without a model.
  // `building`: `onboarded` turns true mid-pipeline, and unmounting would drop the stage queue.
  if (booted && (!source?.onboarded || building)) {
    return (
      <Suspense fallback={null}>
        <Setup
          source={source}
          job={job}
          onJob={setJob}
          onBuilding={setBuilding}
          onChanged={() => {
            void refreshSource();
          }}
        />
      </Suspense>
    );
  }

  return (
    <div
      // Only Chat has a list column. Boards and Agents open on a grid of cards, and a board or
      // an agent opens over the full width: tiles and a canvas need the room more than switching
      // needs a list beside them.
      className={`app ${view === "chat" ? "" : "no-nav"}`}
    >
      <Rail
        view={view}
        jobRunning={Boolean(job && !job.done)}
        onSelect={(next) => {
          if (next === "chat") window.location.hash = "";
          else if (next === "dashboards") showBoards();
          else if (next === "agents") showAgents();
          else if (next === "mcp") window.location.hash = "#mcp";
          else showData();
        }}
      />

      {view === "chat" ? (
        <ChatNav
          chats={chats}
          activeId={activeId}
          onSelect={(id) => void open(id)}
          onCreate={() => void create()}
          onRename={(id, title) => void rename(id, title)}
          onDelete={(id) => void remove(id)}
        />
      ) : null}

      <Suspense fallback={null}>
        {drawer !== null && (
          <WarehouseDrawer
            editing={editing}
            onCancel={() => setDrawer(null)}
            onConnect={async (body) => {
              await warehousesApi.addWarehouse(body);
              setDrawer(null);
              showData();
              await refreshSource();
            }}
            onSave={async (body) => {
              if (editing) await warehousesApi.editWarehouse(editing.key, body);
              setDrawer(null);
              await refreshSource();
            }}
          />
        )}
      </Suspense>

      <Suspense fallback={<main className="main" />}>
        {view === "dashboards" ? (
          <main className="main">
            {boardError && <p className="banner bad">{boardError}</p>}
            {openBoard ? (
              <Dashboard
                key={openBoard}
                id={openBoard}
                onListed={() => void refreshDashboards()}
                onBack={() => showBoards()}
                onDeleted={() => {
                  void refreshDashboards();
                  showBoards();
                }}
              />
            ) : (
              <DashboardGrid
                dashboards={dashboards}
                error={unlisted.boards}
                onOpen={(id) => showBoards(id)}
                onCreate={() => void createBoard()}
                onRetry={() => void refreshDashboards()}
              />
            )}
          </main>
        ) : view === "agents" ? (
          <main className="main">
            {openAgent ? (
              <AgentPage
                key={openAgent}
                agent={openAgent}
                // Stable, because the page reloads whenever this changes.
                onListed={refreshAgents}
                onBack={() => showAgents()}
              />
            ) : (
              <AgentGrid
                agents={agents}
                error={unlisted.agents}
                onOpen={(name) => showAgents(name)}
                onCreate={() => setNamingAgent(true)}
                onRetry={() => void refreshAgents()}
              />
            )}
            {namingAgent && (
              <NameDialog
                title="New agent"
                confirmLabel="Create"
                onCancel={() => setNamingAgent(false)}
                onSave={async (title) => {
                  await createAgent(folderName(title), title);
                  setNamingAgent(false);
                }}
              />
            )}
          </main>
        ) : view === "mcp" ? (
          <main className="main">
            <McpPage />
          </main>
        ) : view === "data" ? (
          // Non-null here: setup owns the screen until a warehouse is modelled.
          <main className="main">
            {source && (
              <DataPage
                source={source}
                job={job}
                onJob={setJob}
                onRefresh={() => void refreshSource()}
                onAdd={() => setDrawer("")}
                onEdit={(key) => setDrawer(key)}
              />
            )}
          </main>
        ) : (
          <main className="main chat-main">
            <ChatHeader
              source={source}
              reading={!booted}
              cubeUrl={cubeUrl}
              onShowData={showData}
              chatRef={chats.find((c) => c.id === activeId)?.ref ?? null}
              asked={items.length > 0}
              onRebind={async (ref) => {
                if (!activeId) return;
                await api.rebindChat(activeId, ref);
                setChats((prev) => prev.map((c) => (c.id === activeId ? { ...c, ref } : c)));
              }}
            />

            <div
              className="transcript"
              ref={scroller}
              onScroll={(e) => {
                const el = e.currentTarget;
                const near =
                  el.scrollHeight - el.scrollTop - el.clientHeight < 80;
                if (near !== pinned.current) {
                  pinned.current = near;
                  setTailing(near);
                }
              }}
            >
              {items.length === 0 && (
                <Welcome
                  entities={entities}
                  onPick={(q) => {
                    if (!activeId)
                      void create().then(() => composer.current?.fill(q));
                    else composer.current?.fill(q);
                  }}
                />
              )}

              <Transcript
                items={items}
                chatId={activeId ?? ""}
                onRetry={
                  busy
                    ? undefined
                    : () => {
                        const asked = items.findLast((item) => item.kind === "user");
                        if (asked?.kind === "user") void send(asked.text, asked.files);
                      }
                }
              />
            </div>

            {!tailing && items.length > 0 && (
              <Button className="jump" onClick={follow}>
                ↓ {busy ? "Jump to what it is writing" : "Jump to the end"}
              </Button>
            )}

            <Composer
              ref={composer}
              chatId={activeId}
              busy={busy}
              disabled={!activeId}
              startedAt={turnStart}
              status={statusOf(items, busy)}
              onSend={(q, files) => void send(q, files)}
              onStop={() => void stop()}
            />
          </main>
        )}
      </Suspense>
    </div>
  );
}
