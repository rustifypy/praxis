/**
 * The warehouses, and the pipeline that builds each one's model. A job is subscribed to, not
 * awaited, so a page refresh re-attaches instead of losing progress.
 */

import { json } from "./api";
import { remember, type DeploymentRow, type Handover } from "./deployment";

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
  /** Every setting but a secret, with its value. */
  settings: Record<string, string>;
  /** Names of the settings that are set; a secret's value is in the compose file, never here. */
  set_keys: string[];
  /** Which of those are secrets: in the compose file someone was given, never in the portal. */
  secret_keys: string[];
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
  /** When the tables were read, epoch seconds; 0 before the first read. */
  read_at: number;
  truncated: boolean;
  notes: string[];
  selection: { schema?: string; tables?: string[] };
  schemas: SchemaInfo[];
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
  /** When it was emitted, epoch seconds. */
  at?: number;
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

/** The tables `read` cached for one warehouse. */
export const tables = (key: string) =>
  json<TableCache>(`/api/onboarding/warehouses/${encodeURIComponent(key)}/tables`);

/** Something the model reads that the warehouse no longer has, and what names it. */
export interface Gone {
  cube: string;
  table: string;
  /** Blank for a table, or a column only a join or key reads. */
  member: string;
  column: string;
  used_by: string[];
}

/** What changed in a warehouse since the model on `ref` was written, compared against the
 *  tables last read. The ref's draft is what is compared, so an undeployed edit counts. */
export interface Drift {
  ref: string;
  read: boolean;
  read_at: number;
  clean: boolean;
  new_tables: { schema: string; table: string; cube: string; columns: number }[];
  new_columns: { cube: string; table: string; column: string; member: string; type: string }[];
  missing_tables: Gone[];
  missing_columns: Gone[];
  retyped: { cube: string; member: string; column: string; was: string; now: string }[];
  unread: string[];
  unread_schemas: string[];
}

export interface Added {
  ref: string;
  cubes: string[];
  columns: string[];
  files: string[];
  notes: string[];
}

export const drift = (key: string, ref = "") =>
  json<Drift>(
    `/api/onboarding/warehouses/${encodeURIComponent(key)}/drift?ref=${encodeURIComponent(ref)}`,
  );

/** Add new tables (`schema.table`) and columns (`cube.column`) to a ref's draft. Deploys
 *  nothing: the Model editor shows them as changes. */
export const addNew = (key: string, body: { ref: string; tables: string[]; columns: string[] }) =>
  post(`/api/onboarding/warehouses/${encodeURIComponent(key)}/drift`, body) as Promise<Added>;

export interface NewWarehouse {
  key: string;
  label: string;
  description: string;
  driver: string;
  values: Record<string, string>;
}

/** Store a warehouse's settings; the first one mints the deployment's secrets. **Starts
 *  nothing**: the running deployment learns of it when the hand-over is run again. */
export async function addWarehouse(body: NewWarehouse): Promise<DeploymentRow> {
  const row = (await post("/api/onboarding/warehouses", body)) as DeploymentRow & {
    handover: Handover;
  };
  remember(row.handover);
  return row;
}

/** A blank value keeps what is stored. A changed setting is owed a re-run of the hand-over. */
export async function editWarehouse(
  key: string,
  body: { label?: string; description?: string; values?: Record<string, string> },
): Promise<DeploymentRow> {
  const row = await json<DeploymentRow & { handover: Handover | null }>(
    `/api/onboarding/warehouses/${encodeURIComponent(key)}`,
    { method: "PATCH", body: JSON.stringify(body) },
  );
  remember(row.handover);
  return row;
}

/** Whether the running Cube can query the warehouse. Passing settles a pending hand-over. */
export const checkWarehouse = (key: string) =>
  post(`/api/onboarding/warehouses/${encodeURIComponent(key)}/check`) as Promise<WarehouseCheck>;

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

/** What removing a warehouse would take with it, and the id that confirms exactly that. */
export interface RemovalPlan {
  key: string;
  tiles: { id: string; board: string; title: string; members: string[]; already_broken: boolean }[];
  prepared: { where: string; title: string; members: string[] }[];
  refs: string[];
  emptied: string[];
  drafts: string[];
  removal_id: string;
}

const warehousePath = (key: string) => `/api/onboarding/warehouses/${encodeURIComponent(key)}`;

/** Without `confirm` the server answers 409 with the plan; this returns it rather than
 *  throwing, since asking is the point. With the plan's id, the job starts. */
export async function removeWarehouse(
  key: string,
  confirm = "",
): Promise<{ plan: RemovalPlan; message: string } | { job: JobState }> {
  const query = confirm ? `?confirm=${encodeURIComponent(confirm)}` : "";
  const response = await fetch(`${warehousePath(key)}${query}`, { method: "DELETE" });
  const body = await response.json().catch(() => ({}));
  if (response.ok) return { job: body as JobState };
  if (response.status === 409 && body?.detail?.plan) {
    return { plan: body.detail.plan as RemovalPlan, message: body.detail.message as string };
  }
  throw new Error(typeof body?.detail === "string" ? body.detail : `remove → ${response.status}`);
}

/** Finish a removal that stopped part way, from what was confirmed when it began. */
export const retryRemoval = (key: string) =>
  post(`${warehousePath(key)}/remove/retry`) as Promise<JobState>;

/** `EventSource` works because the token is a cookie; the server replays its buffer first, so
 *  reconnecting after a refresh is identical to connecting. */
export function watchJob(onEvent: (event: JobEvent) => void): () => void {
  const stream = new EventSource("/api/onboarding/pipeline/job/stream");
  stream.onmessage = (message) => onEvent(JSON.parse(message.data) as JobEvent);
  // The server closes the stream after job_end; EventSource would reconnect forever.
  stream.onerror = () => stream.close();
  return () => stream.close();
}
