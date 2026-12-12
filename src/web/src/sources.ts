/**
 * The deployment, its warehouses, the model-building pipeline and the model. A job is
 * subscribed to, not awaited, so a page refresh re-attaches instead of losing progress.
 */

import { json, streamTurn } from "./api";

export type StepName = "cubes" | "describe" | "views";

export const STEP_LABEL: Record<StepName, string> = {
  cubes: "Build cubes",
  describe: "Describe with AI",
  views: "Build views",
};

/** Includes `read`: it has no step row but appears in a job's progress. */
export const ACTION_LABEL: Record<string, string> = {
  ...STEP_LABEL,
  read: "Read the database",
  remove: "Remove the warehouse",
};

/** Four stages to a person; `read` has no `steps` row only because it writes no model files. */
export type StageName = StepName | "read";

/** From `serving.state`. No "stopped": the portal starts nothing, so it never observes a stop. */
export type ServingState =
  "not deployed" | "unreachable" | "broken" | "empty" | "ok";

const SERVING_NOTE: Record<Exclude<ServingState, "ok">, string> = {
  "not deployed": "not deployed",
  unreachable: "not answering",
  broken: "model not compiling",
  empty: "no model yet",
};

interface StepRecord {
  status?: "done" | "error";
  finished_at?: number;
  summary?: Record<string, unknown>;
  notes?: string[];
  errors?: Record<string, string>;
  error?: string;
}

/** The last time the running Cube was asked to query a warehouse. Empty: never asked. */
export interface WarehouseCheck {
  status?: "running" | "ok" | "failed";
  detail?: string;
  started_at?: number;
  finished_at?: number;
}

/** One warehouse. Every field but its credential values. */
export interface WarehouseRow {
  /** Short and permanent: the folder its model lives in and the prefix of every name. */
  key: string;
  /** Shown in place of the key; the key itself when none was given. */
  label: string;
  description: string;
  driver: string;
  credential_keys: string[];
  /** Half removed: its folders or its row are still there. Retrying finishes it. */
  removing: boolean;
  /** Its cubes have been built at least once, which fixes its driver. */
  modelled: boolean;
  steps: Partial<Record<StepName, StepRecord>>;
  last_check: WarehouseCheck;
  /** The ref the last build targeted. */
  built_on: string;
  /** Every ref holding this warehouse's folders. */
  refs: string[];
  /** On the default ref. */
  cubes: string[];
  views: string[];
}

/** Why a key is owed a re-run of the semantic hand-over. */
export interface Pending {
  since?: number;
  removed?: boolean;
}

export interface DeploymentRow {
  /** The model store's address, which also proxies Cube; "" until deployed. */
  store_url: string;
  /** Where the agent runs Python, or "". Optional, and not part of `deployed`. */
  sandbox_url: string;
  /** Whether the semantic layer's address is set — told, not arranged, by the portal. */
  deployed: boolean;
  /** Both addresses **and** a model in the store: whether the wizard is still owed. */
  onboarded: boolean;
  /** What a chat, a dashboard and a build use when they name no ref. */
  default_ref: string;
  /** Warehouses changed since the running deployment was last checked against them. */
  pending_apply: Record<string, Pending>;
  warehouses: WarehouseRow[];
  health: Reached;
  /** What Cube is serving now, from /v1/meta; `steps` is only what this portal did. */
  serving: { cubes: number; views: string[]; described: number } | null;
  /** Why `serving` is null: a stopped container and a model that won't compile look alike. */
  serving_state: ServingState;
  /** Why the model store did not answer, or "". */
  store_error: string;
  /** Why the sandbox is unavailable, or "". Never fatal. */
  sandbox_reason: string;
}

/** What a page names the deployment by: its warehouse, while there is one. */
export function deploymentName(source: DeploymentRow): string {
  const [first, ...rest] = source.warehouses;
  if (!first) return "No warehouse";
  return rest.length ? `${source.warehouses.length} warehouses` : first.label;
}

interface TableInfo {
  name: string;
  columns: number;
  primary_key: string[];
  references: string[];
  /** Nothing points at it, so it is where additive facts live. */
  fact: boolean;
}

export interface SchemaInfo {
  schema: string;
  tables: TableInfo[];
}

/** The *warehouse's* tables cached by `read`, for the picker. Not the served model. */
export interface TableCache {
  read: boolean;
  truncated: boolean;
  notes: string[];
  selection: { schema?: string; tables?: string[] };
  schemas: SchemaInfo[];
}

/** Parsed by the agent's own `Catalog.from_meta`; `operators` is what the gate accepts. */
export interface ServedMember {
  id: string;
  name: string;
  kind: "measure" | "dimension" | "segment";
  type: string;
  title: string;
  description: string;
  ai_context: string;
  granularities: string[];
  operators: string[];
  /** On a view member, the cube member it re-exports. Empty on a cube's own members. */
  alias: string;
  /** On a cube member, the views that expose it. Empty: reachable only via the cube. */
  exposed_by: string[];
}

interface ServedFolder {
  name: string;
  members: string[];
}

export interface ServedEntity {
  /** The model file defining it, "" when nothing in this model does. */
  file: string;
  name: string;
  is_view: boolean;
  title: string;
  description: string;
  ai_context: string;
  folders: ServedFolder[];
  members: ServedMember[];
  /** A view's cubes. Empty on a cube. */
  draws_from: string[];
  /** A cube's views. Empty on a view, and empty on a cube no view reaches. */
  exposed_by: string[];
}

export interface ServedModel {
  /** Files defining entities Cube is not serving — usually one that failed to compile. */
  unloaded: string[];
  /** False when Cube would not answer; `error` says why. */
  serving: boolean;
  error: string;
  entities: ServedEntity[];
  /** Over cubes only, since view members are re-exports. Absent when Cube would not answer. */
  counts?: ModelCounts;
}

export interface ModelCounts {
  cubes: number;
  views: number;
  members: number;
  /** Cube members some view re-exports — never all, since views omit surrogate keys. */
  exposed: number;
  described: number;
}

export interface Closure {
  tables: string[];
  /** Pulled in by foreign key because the picked tables reference them. */
  added: string[];
  cut_joins: string[];
  keyless: string[];
}

export interface JobEvent {
  type:
    "job_start" | "step_start" | "progress" | "log" | "step_end" | "job_end";
  data: Record<string, any>;
  seq: number;
}

export interface JobState {
  id: string | null;
  /** The warehouse a build job is for, and the ref it writes. */
  key?: string;
  ref?: string;
  steps?: string[];
  current?: string;
  started_at?: number;
  done?: boolean;
  error?: string;
  events?: JobEvent[];
}

const post = (path: string, body?: unknown) =>
  json(path, { method: "POST", body: JSON.stringify(body ?? {}) });


/** The deployment, or null before the first warehouse has been added. */
export const deployment = () => json<DeploymentRow | null>("/api/onboarding/deployment");
/** The tables `read` cached for one warehouse. */
export const tables = (key: string) =>
  json<TableCache>(`/api/onboarding/warehouses/${encodeURIComponent(key)}/tables`);

/** The compiled model for one ref; blank is the default ref. */
export const model = (ref = "") =>
  json<ServedModel>(`/api/ide/model?ref=${encodeURIComponent(ref)}`);

/** Probe now rather than waiting out the server's 15s health cache. */
export const probe = () => post("/api/onboarding/deployment/probe") as Promise<DeploymentRow>;

export interface NewWarehouse {
  key: string;
  label: string;
  description: string;
  driver: string;
  values: Record<string, string>;
}

/** Store a warehouse's settings; the first one mints the deployment's secrets. **Starts
 *  nothing**: the running deployment learns of it when the hand-over is run again. */
export const addWarehouse = (body: NewWarehouse) =>
  post("/api/onboarding/warehouses", body) as Promise<DeploymentRow>;

/** A blank value keeps what is stored. A changed setting is owed a re-run of the hand-over. */
export const editWarehouse = (
  key: string,
  body: { label?: string; description?: string; values?: Record<string, string> },
) =>
  json<DeploymentRow>(`/api/onboarding/warehouses/${encodeURIComponent(key)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

/** Whether the running Cube can query the warehouse. Passing settles a pending hand-over. */
export const checkWarehouse = (key: string) =>
  post(`/api/onboarding/warehouses/${encodeURIComponent(key)}/check`) as Promise<WarehouseCheck>;

export type Service = "semantic" | "sandbox";

/** A download, not a fetch: it carries credentials, which should never land in the DOM. */
export const composeUrl = (service: Service) => `/api/onboarding/deployment/${service}/compose`;

/** Whether a deployment answers — the wizard's check and the health probe share this shape. */
export interface Reached {
  ok: boolean;
  /** A word, for the chip. */
  status: string;
  /** A sentence, for the panel beside it. */
  detail: string;
  /** Not reasons to refuse (e.g. a contract mismatch); shown either way. */
  warnings: string[];
}

/** Step two of connecting. Each address is checked before it is stored; `checked` says which
 *  failed and why. */
export const deployed = (body: { store_url?: string; sandbox_url?: string }) =>
  json<{ checked: Partial<Record<Service, Reached>>; deployment: DeploymentRow }>("/api/onboarding/deployment", {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const closure = (key: string, schema_name: string, tables: string[]) =>
  post(`/api/onboarding/warehouses/${encodeURIComponent(key)}/closure`, {
    schema_name,
    tables,
  }) as Promise<Closure>;

/** Start one stage for one warehouse. Answers as soon as the job exists, not when it finishes.
 *  A blank ref is the default ref; the build replaces only that warehouse's folders on it. */
export const runStage = (
  key: string,
  stage: StageName,
  body: { schema_name?: string; tables?: string[] | null; ref?: string } = {},
) =>
  post(
    `/api/onboarding/pipeline/${encodeURIComponent(key)}/${stage}`,
    body,
  ) as Promise<JobState>;

export const job = () => json<JobState>("/api/onboarding/pipeline/job");
export const cancelJob = () =>
  json("/api/onboarding/pipeline/job", { method: "DELETE" });

// --- refs -----------------------------------------------------------------------------

/** What would be left without a ref, counted so deleting one can say so first. */
export interface RefUses {
  chats: number;
  boards: number;
  editor_chats: number;
}

/** One ref: a whole, independent copy of the model. Every ref is edited and saved the same
 *  way, `main` included. */
export interface RefInfo {
  name: string;
  /** Shown in place of the name; the name itself never changes. */
  label: string;
  description: string;
  /** The ref it was copied from, once. Nothing relates them afterwards. */
  created_from: string;
  default: boolean;
  rev: number;
  /** The draft on this machine differs from what is saved. */
  dirty: boolean;
  /** The warehouses whose folders this ref holds. */
  warehouses: string[];
  /** Model files outside every warehouse's folders. Cube still compiles them. */
  stray: string[];
  uses: RefUses;
}

export interface Refs {
  /** What a chat, a dashboard, a Run and a build use when they name no ref. */
  default: string;
  max_refs: number;
  refs: RefInfo[];
  /** Check refs a build kept because Cube refused the model it built. Read-only. */
  rejected: string[];
}

export interface BrokenQuery {
  /** "tile". */
  kind: string;
  /** The dashboard it sits on. */
  where: string;
  title: string;
  members: string[];
  nearest: Record<string, string[]>;
}

/** Saved queries checked against one ref's model; `broken` holds only what was not already
 *  broken before. */
export interface Impact {
  checked: number;
  broken: BrokenQuery[];
}

/** What Cube makes of one ref's model. `entities` is what it serves for that ref. */
export interface ModelValidation {
  ref: string;
  compiled: boolean;
  compile_error: string;
  entities: string[];
  member_errors: Record<string, string>;
  impact: Impact | null;
}

/** A ref's draft; `dirty`/`deleted` are against what was saved when it was opened. */
export interface ModelFiles {
  ref: string;
  editable: boolean;
  files: string[];
  dirty: string[];
  deleted: string[];
  /** The revision the draft was opened from. */
  rev: number;
  /** Someone saved the ref after this draft was opened. A save would be refused. */
  stale: boolean;
}

/** `ok` is the gate passing *and* Cube compiling; `member_errors` and `impact` never make it
 *  false here — breaking a tile is Save's business to refuse. */
export interface CheckResult {
  ref: string;
  ok: boolean;
  /** Gate refusals — append-only violations, malformed YAML, a view Cube would reject. */
  errors: string[];
  warnings: string[];
  compiled: boolean;
  compile_error: string;
  member_errors: Record<string, string>;
  /** Null when nothing compiled, so there was no catalog to check saved queries against. */
  impact: Impact | null;
}

/** A save is refused as `rejected` (the gate or Cube) or `broken` (saved queries, which
 *  `force` saves past). `saved` is whether a new revision now exists. */
export interface SaveResult extends CheckResult {
  saved: boolean;
  kind: string;
  reason: string;
  rev: number;
}

export interface DefaultMove {
  moved: boolean;
  default: string;
  /** What moving it breaks; it does not move while anything would, unless forced. */
  impact: Impact | null;
}

export interface RefDeletion {
  deleted: boolean;
  uses: RefUses;
  refs?: Refs;
}

const refPath = (ref: string) => `/api/ide/refs/${encodeURIComponent(ref)}`;

export const refs = () => json<Refs>("/api/ide/refs");

/** A new ref is a copy of `from` (blank: the default) and is related to nothing afterwards. */
export const createRef = (body: { name: string; label?: string; description?: string; from?: string }) =>
  post("/api/ide/refs", body) as Promise<Refs>;

export const updateRef = (ref: string, body: { label?: string; description?: string }) =>
  json<Refs>(refPath(ref), { method: "PATCH", body: JSON.stringify(body) });

/** Without `confirm`, answers what uses the ref and deletes nothing. */
export const deleteRef = (ref: string, confirm = false) =>
  json<RefDeletion>(`${refPath(ref)}?confirm=${confirm}`, { method: "DELETE" });

export const makeDefault = (ref: string, force = false) =>
  post(`${refPath(ref)}/default?force=${force}`) as Promise<DefaultMove>;

/** Save the whole draft as the ref's next revision. Cube compiles it on a throwaway ref
 *  first; a 409 is someone else's save (or one in progress) and the draft is kept. */
export const saveRef = (ref: string, force = false) =>
  post(`${refPath(ref)}/save`, { force }) as Promise<SaveResult>;

/** A model a build could not install, kept read-only at its check ref. */
export const rejectedModel = (ref: string) =>
  json<{ ref: string; files: Record<string, string>; compiled: boolean; compile_error: string }>(
    `${refPath(ref)}/rejected`,
  );

/** Every model file the editor may open on a ref, checked out if it never has been. */
export const modelFiles = (ref: string) =>
  json<ModelFiles>(`/api/ide/files?ref=${encodeURIComponent(ref)}`);

export const modelFile = (path: string, ref: string) =>
  json<{ path: string; ref: string; text: string }>(
    `/api/ide/files/${path}?ref=${encodeURIComponent(ref)}`,
  );

/** Write one file into the ref's draft. Local: nothing is saved and nothing compiles. */
export const saveFile = (path: string, ref: string, text: string) =>
  json<{ ref: string; path: string; dirty: string[] }>(`/api/ide/files/${path}`, {
    method: "PUT",
    body: JSON.stringify({ ref, text }),
  });

/** Drop one file from the ref's draft. 404 when it was not there. */
export const deleteFile = (path: string, ref: string) =>
  json<{ ref: string; path: string; deleted: string[] }>(
    `/api/ide/files/${path}?ref=${encodeURIComponent(ref)}`,
    { method: "DELETE" },
  );

/** Put the draft back to what was saved when it was opened — one file, or all of it. */
export const discardDraft = (ref: string, path?: string) =>
  post("/api/ide/discard", { ref, path: path ?? null }) as Promise<ModelFiles>;

/** Would Cube accept the whole draft? Compiled on a throwaway ref; **nothing is saved.**
 *  A refused model is still a 200 — read `ok`. */
export const checkChanges = (ref: string) =>
  post("/api/ide/check", { ref }) as Promise<CheckResult>;

// --- the editor chat -----------------------------------------------------------------

export const createEditChat = (ref: string) =>
  post("/api/ide/chats", { ref }) as Promise<{
    id: string;
    title: string;
    ref: string;
  }>;

/** The agent reads the ref's draft, so text not yet written to it is invisible to it. */
export const sendEditMessage = (chatId: string, question: string, signal: AbortSignal) =>
  streamTurn(`/api/ide/chats/${chatId}/messages`, { question }, signal);

/** `EventSource` works because the token is a cookie; the server replays its buffer first, so
 *  reconnecting after a refresh is identical to connecting. */
export function watchJob(onEvent: (event: JobEvent) => void): () => void {
  const stream = new EventSource("/api/onboarding/pipeline/job/stream");
  stream.onmessage = (message) => onEvent(JSON.parse(message.data) as JobEvent);
  // The server closes the stream after job_end; EventSource would reconnect forever.
  stream.onerror = () => stream.close();
  return () => stream.close();
}

/** The model in one phrase. Uses `serving_state`, since a null `serving` can't tell a compile
 *  failure from a stopped container. */
export function servingNote(source: DeploymentRow): string {
  return source.serving_state === "ok" && source.serving
    ? servingSummary(source.serving)
    : SERVING_NOTE[source.serving_state as Exclude<ServingState, "ok">];
}

/** "11 cubes, 3 views, all described". */
function servingSummary(serving: NonNullable<DeploymentRow["serving"]>): string {
  const total = serving.cubes + serving.views.length;
  const parts = [`${serving.cubes} cube${serving.cubes === 1 ? "" : "s"}`];
  if (serving.views.length) {
    parts.push(
      `${serving.views.length} view${serving.views.length === 1 ? "" : "s"}`,
    );
  }
  if (serving.described) {
    parts.push(
      serving.described >= total
        ? "all described"
        : `${serving.described} described`,
    );
  }
  return parts.join(", ");
}

export function healthOf(source: DeploymentRow): {
  tone: "ok" | "warn" | "bad";
  label: string;
} {
  // Not a fault — the normal state before the compose file is run — so not red.
  if (!source.deployed) return { tone: "warn", label: "not deployed" };
  if (!source.health.ok) {
    return { tone: "bad", label: source.health.detail || source.health.status };
  }
  return { tone: "ok", label: "connected" };
}
