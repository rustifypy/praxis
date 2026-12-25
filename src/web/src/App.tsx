import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import * as api from "./api";
import { ChatHeader } from "./components/ChatHeader";
import { ChatNav } from "./components/ChatNav";
import { ChatPanel, useTurn } from "./components/ChatPanel";
import type { ComposerHandle } from "./components/Composer";
import { DashboardGrid } from "./components/DashboardGrid";
import { NameDialog } from "./components/NameDialog";
import { NewChatDialog } from "./components/NewChatDialog";
import { AgentGrid, folderName } from "./components/AgentGrid";
import { Rail } from "./components/Rail";
import type { Mode } from "./components/Rail";
import { SetupNav, owed, setupHash, setupRoute } from "./components/SetupNav";
import type { Section } from "./components/SetupNav";
import { questionsFor } from "./components/Welcome";
import { buildTranscript } from "./events";
import { useHash } from "./hooks";
import * as warehousesApi from "./warehouses";
import * as deploymentApi from "./deployment";
import type { DeploymentRow } from "./deployment";
import type { JobState } from "./warehouses";
import type { Chat, DashboardRow, AgentSummary } from "./types";
import { lazyPart } from "./components/Stale";

/** Where the folded Setup column is remembered, as the theme is. */
const SETUP_FOLDED = "praxis.setup-folded";

// Chat is the landing page and ships in the entry chunk; every other page loads on first visit.
const WarehouseDrawer = lazyPart(() =>
  import("./components/WarehouseForm").then((m) => m.WarehouseDrawer),
);
const Dashboard = lazyPart(() => import("./components/Dashboard").then((m) => m.Dashboard));
const AgentPage = lazyPart(() => import("./components/AgentPage").then((m) => m.AgentPage));
const McpPage = lazyPart(() => import("./components/McpPage").then((m) => m.McpPage));
const Onboarding = lazyPart(() =>
  import("./components/Onboarding").then((m) => m.Onboarding),
);
const Warehouses = lazyPart(() => import("./components/Warehouses").then((m) => m.Warehouses));
const ModelPage = lazyPart(() => import("./components/ModelPage").then((m) => m.ModelPage));
const AssistantPage = lazyPart(() =>
  import("./components/AssistantPage").then((m) => m.AssistantPage),
);
const DeploymentPage = lazyPart(() =>
  import("./components/DeploymentPage").then((m) => m.DeploymentPage),
);

export default function App() {
  const [chats, setChats] = useState<Chat[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  // The ref a chat not made yet will be made on; `""` until chosen, which is the default.
  const [newRef, setNewRef] = useState("");
  const [cubeUrl, setCubeUrl] = useState("");
  const [entities, setEntities] = useState<
    { name: string; view: boolean; members: number }[]
  >([]);
  const [fatal, setFatal] = useState<string | null>(null);
  // Without it, `source` being null on first paint flashes the setup wizard.
  const [booted, setBooted] = useState(false);

  // The hash is the only state: a mirrored React copy disagrees with it after a back button.
  const hash = useHash();
  const view: Mode = hash.startsWith("#setup")
    ? "setup"
    : hash.startsWith("#agents")
      ? "agents"
      : hash.startsWith("#boards")
        ? "dashboards"
        : "chat";
  const setup = setupRoute(hash);
  // The pages these were before Setup, so a bookmark still lands where it meant.
  useEffect(() => {
    if (hash.startsWith("#data")) window.location.replace(setupHash("warehouses"));
    else if (hash.startsWith("#mcp")) window.location.replace(setupHash("access"));
  }, [hash]);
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
  // Remembered like the theme: whoever folds it wants the room on every visit.
  const [setupFolded, setSetupFolded] = useState(() => localStorage.getItem(SETUP_FOLDED) === "1");
  const editing = drawer ? source?.warehouses.find((w) => w.key === drawer) : undefined;

  const composer = useRef<ComposerHandle>(null);

  /** A chat row is made on the first thing that needs one — a question, a file, a ref — so an
   *  empty "New chat" never lands in the list. */
  const ensure = async () => {
    if (activeId) return activeId;
    const chat = await api.createChat(newRef);
    setChats((prev) => [chat, ...prev]);
    setActiveId(chat.id);
    return chat.id;
  };

  const turn = useTurn({
    async *stream(question, files, signal) {
      yield* api.sendMessage(await ensure(), question, files, signal);
    },
    stop: () => (activeId ? api.stopChat(activeId) : Promise.resolve()),
    // The list shows a chat's title, which its first turn writes.
    onDone: () => void api.listChats().then(setChats),
  });
  const { reset } = turn;
  const suggestions = useMemo(() => questionsFor(entities), [entities]);

  const open = useCallback(
    async (id: string) => {
      setActiveId(id);
      reset();
      reset(buildTranscript(await api.chatEvents(id)));
    },
    [reset],
  );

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

  // Named, and put on a ref, in the app's own sheet, which also shows a failure to make it.
  const [namingBoard, setNamingBoard] = useState(false);
  const createBoard = useCallback(
    async (title: string, ref: string) => {
      const made = await api.createDashboard(title, ref);
      setNamingBoard(false);
      await refreshDashboards();
      showBoards(made.id);
    },
    [refreshDashboards, showBoards],
  );

  const createAgent = useCallback(
    async (name: string, title: string, ref: string) => {
      await api.createAgent(name, title, ref);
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

  const showSetup = useCallback(
    (section: Section = "warehouses", rest = "") => {
      window.location.hash = setupHash(section, rest);
      void refreshSource();
    },
    [refreshSource],
  );
  const owes = owed(source, job);

  // New chat asks which ref first, showing what each holds; the chat is made on its first
  // question, on the ref chosen here.
  const [startingChat, setStartingChat] = useState(false);
  const create = useCallback(() => setStartingChat(true), []);
  const start = useCallback(
    (ref: string) => {
      setStartingChat(false);
      setNewRef(ref);
      setActiveId(null);
      reset();
      window.location.hash = "";
    },
    [reset],
  );

  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        create();
      }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [create]);

  const remove = async (id: string) => {
    await api.deleteChat(id);
    const remaining = chats.filter((c) => c.id !== id);
    setChats(remaining);
    if (id === activeId) {
      setActiveId(null);
      reset();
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
        <Onboarding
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
      className={`app ${
        view === "chat" || view === "setup" ? "" : "no-nav"
      } ${view === "setup" && setupFolded ? "nav-folded" : ""}`}
    >
      <Rail
        view={view}
        attention={owes.warehouses || owes.assistant || owes.deployment || ""}
        onSelect={(next) => {
          if (next === "chat") window.location.hash = "";
          else if (next === "dashboards") showBoards();
          else if (next === "agents") showAgents();
          else showSetup(view === "setup" ? setup.section : "warehouses");
        }}
      />

      {view === "chat" ? (
        <ChatNav
          chats={chats}
          activeId={activeId}
          onSelect={(id) => void open(id)}
          onCreate={create}
          onRename={(id, title) => void rename(id, title)}
          onDelete={(id) => void remove(id)}
        />
      ) : view === "setup" ? (
        <SetupNav
          section={setup.section}
          owes={owes}
          folded={setupFolded}
          onFold={(next) => {
            setSetupFolded(next);
            if (next) localStorage.setItem(SETUP_FOLDED, "1");
            else localStorage.removeItem(SETUP_FOLDED);
          }}
          onSelect={(next) => showSetup(next)}
        />
      ) : null}

      {startingChat && (
        <NewChatDialog onCancel={() => setStartingChat(false)} onStart={start} />
      )}

      <Suspense fallback={null}>
        {drawer !== null && (
          <WarehouseDrawer
            editing={editing}
            onCancel={() => setDrawer(null)}
            onConnect={async (body) => {
              const added = await warehousesApi.addWarehouse(body);
              setDrawer(null);
              showSetup("warehouses", added.warehouses.at(-1)?.key ?? "");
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
                onCreate={() => setNamingBoard(true)}
                onRetry={() => void refreshDashboards()}
              />
            )}
            {namingBoard && (
              <NameDialog
                title="New dashboard"
                initial=""
                confirmLabel="Create"
                withRef
                onCancel={() => setNamingBoard(false)}
                onSave={createBoard}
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
                withRef
                onCancel={() => setNamingAgent(false)}
                onSave={async (title, ref) => {
                  await createAgent(folderName(title), title, ref);
                  setNamingAgent(false);
                }}
              />
            )}
          </main>
        ) : view === "setup" ? (
          // Non-null here: onboarding owns the screen until a warehouse is modelled.
          <main className="main">
            {source && setup.section === "warehouses" && (
              <Warehouses
                source={source}
                job={job}
                open={setup.rest}
                onOpen={(key) => showSetup("warehouses", key)}
                onJob={setJob}
                onRefresh={() => void refreshSource()}
                onAdd={() => setDrawer("")}
                onEdit={(key) => setDrawer(key)}
              />
            )}
            {source && setup.section === "model" && (
              <ModelPage
                source={source}
                job={job}
                onRefresh={() => void refreshSource()}
              />
            )}
            {setup.section === "assistant" && (
              <AssistantPage onChanged={() => void refreshSource()} />
            )}
            {setup.section === "access" && <McpPage />}
            {source && setup.section === "deployment" && (
              <DeploymentPage source={source} onRefresh={() => void refreshSource()} />
            )}
          </main>
        ) : (
          <main className="main">
            <ChatHeader
              source={source}
              reading={!booted}
              cubeUrl={cubeUrl}
              onShowData={() => showSetup()}
              chatRef={activeId ? (chats.find((c) => c.id === activeId)?.ref ?? null) : newRef}
              asked={turn.items.length > 0}
              onRebind={async (ref) => {
                // A chat not made yet is made on its first question, on the ref chosen here.
                if (!activeId) {
                  setNewRef(ref);
                  return;
                }
                await api.rebindChat(activeId, ref);
                setChats((prev) => prev.map((c) => (c.id === activeId ? { ...c, ref } : c)));
              }}
            />

            <ChatPanel
              ref={composer}
              turn={turn}
              chatId={activeId}
              attach
              ensure={ensure}
              placeholder="Ask about your data…"
              title="Ask about your data"
              intro="Questions become governed Cube queries — never raw SQL. Every step shows up below, including the ones the gate rejects."
              suggestions={suggestions}
            />
          </main>
        )}
      </Suspense>
    </div>
  );
}
