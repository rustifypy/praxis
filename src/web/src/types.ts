type EventType =
  | "user"
  | "thinking"
  | "text"
  | "tool_start"
  | "output"
  | "approval"
  | "proposal"
  | "tool_end"
  | "compacted"
  | "error"
  | "done";

export interface AgentEvent {
  id: string;
  type: EventType;
  // Live events carry `delta`; replayed ones carry the whole `text`.
  data: Record<string, any>;
  parent_id: string | null;
  depth: number;
  seq?: number;
  turn_id?: string;
}

export interface Chat {
  id: string;
  title: string;
  /** 'question' or 'model' — which agent this chat runs. */
  kind: string;
  /** The ref it reads: the one a 'model' chat edits, or the one a question chat asks, `""`
   *  following the default. A question chat's is fixed once something has been asked. */
  ref: string;
  created_at: number;
  updated_at: number;
}

/** Computed server-side by `shape.columns_of`, so the table and chart agree. */
export interface ResultColumn {
  id: string;
  label: string;
  kind: "time" | "dimension" | "measure";
  type: string;
  /** Cube's own display format for a measure: `currency`, `percent`, or empty. */
  format: string;
  align: "left" | "right";
}

export type ChartType =
  | "line"
  | "area"
  | "stacked_area"
  | "bar"
  | "stacked_bar"
  | "grouped_bar"
  | "hbar"
  | "donut"
  | "scatter"
  | "heatmap"
  | "gauge"
  | "sparkline"
  | "kpi"
  | "stat";

/** Column ids only — labels and formats come from `ResultColumn`. A null chart is normal. */
export interface ChartSpec {
  type: ChartType;
  y: string[];
  x: string;
  /** Column whose values split `y` into one line each. Empty for a single series. */
  series: string;
  /** The figure a gauge is measured against. Null on every other type. */
  target?: number | null;
}

export interface ToolEnd {
  ok: boolean;
  chart?: ChartSpec | null;
  sql?: string;
  query?: unknown;
  rows_total?: number;
  columns?: ResultColumn[];
  /** Handle for the whole result set. Empty on the `/ask` path, which has no chat. */
  result_id?: string;
  preview?: Record<string, unknown>[];
  duration_ms?: number;
  warnings?: string[];
  errors?: string[];
  hits?: number;
  /** What a dashboard tool did, in a few words; they may not put state in an event. */
  note?: string;
  /** A query filtered by an earlier result's values, to answer across two warehouses. */
  lookup?: {
    result_id: string;
    column: string;
    member: string;
    values: number;
    across?: string[];
    confirmed?: boolean;
  };
  /** Workspace paths a script wrote or changed, from `run_python`. */
  wrote?: string[];
  /** What a script printed, trimmed. The whole of it is in the workspace log. */
  output?: string;
}

/** `live` marks a block still streaming; replayed transcripts never set it. */
export type Item =
  /** `files`: workspace paths uploaded with the question — an upload has no turn of its own. */
  | { kind: "user"; text: string; files: string[] }
  | { kind: "thinking"; text: string; open: boolean; live: boolean; startedAt?: number; ms?: number }
  | { kind: "answer"; text: string; live: boolean }
  | {
      kind: "tool";
      tool: string;
      /** Pairs this step with its `tool_end`, `output` and `approval`. */
      call: string;
      label: string;
      query?: unknown;
      end?: ToolEnd;
      startedAt?: number;
      ms?: number;
      /** What a running script has printed so far. Live only; replay reads `end`. */
      live?: string;
      /** The script about to run, from the `approval` event. Live only. */
      script?: string;
      /** Waiting on a click. Not derived from `script`: "always" approves with no event. */
      awaiting?: boolean;
      /** What a step other than a script asks, such as whether two warehouses' columns are one
       *  key. Live only, like `script`. */
      question?: string;
    }
  /** `rows` is the head the event carried; `rowCount` is the true total, fetched via `resultId`. */
  | {
      kind: "result";
      resultId: string;
      label: string;
      columns: ResultColumn[];
      rows: Record<string, unknown>[];
      rowCount: number;
      chart: ChartSpec | null;
    }
  /** What a script wrote; `label` is the script. */
  | { kind: "files"; label: string; paths: string[] }
  /** A model file the editor agent wants to write; reviewed in the editor pane, not here.
   *  `text` is null for a proposed deletion. */
  | { kind: "proposal"; path: string; text: string | null; ref: string }
  | { kind: "compacted"; before: number; after: number }
  | { kind: "error"; message: string };

/** `desktop` and `cli` are built from the address the server binds, not the browser's. */
export interface McpAccess {
  /** The ref this connection reads; `""` follows the default. */
  ref: string;
  /** Every ref that has a connection, and whether each is on. */
  connections: { ref: string; enabled: boolean }[];
  enabled: boolean;
  token: string;
  url: string;
  desktop: string;
  cli: string;
  tools: { name: string; description: string }[];
}

export interface DashboardRow {
  id: string;
  title: string;
  /** The ref its tiles are asked of; `""` follows the default. */
  ref: string;
  tiles: number;
  /** What the board shows, which is what tells one card from another. */
  tile_titles: string[];
  refreshed_at: number | null;
  updated_at: number;
}

export interface TileRow {
  id: string;
  title: string;
  query: unknown;
  chart: TileChart;
}

/** `table` has no axes — it draws whatever columns the query returned. */
export interface TileChart {
  type: ChartType | "table";
  y?: string[];
  x?: string;
  series?: string;
  target?: number | null;
}

export interface TileDelta {
  column: string;
  label: string;
  value: number;
  previous: number;
  change: number;
  /** Null when the previous value was zero; the absolute change is still shown. */
  percent: number | null;
}

export interface TileResultRow {
  /** Why this tile draws a table instead of its chart. Recomputed on every read. */
  degraded: string;
  columns: ResultColumn[];
  rows: Record<string, unknown>[];
  row_count: number;
  /** What Cube resolved each dateRange to — the only sign a refresh moved the window. */
  resolved_ranges: Record<string, string[]>;
  duration_ms: number | null;
  /** Rows were pruned; the count survives. */
  pruned: boolean;
  deltas: TileDelta[];
  compared_at: number | null;
}

export interface LayoutItem {
  tile: string;
  span: number;
}

export interface DashboardDetail {
  id: string;
  title: string;
  ref: string;
  tiles: TileRow[];
  layout: { columns: number; items: LayoutItem[] };
  /** From `layout.MAX_COLUMNS`. */
  max_columns: number;
  layout_version: number | null;
  history: { version: number; note: string; created_at: number }[];
  run: {
    id: string;
    status: string;
    started_at: number;
    finished_at: number | null;
  } | null;
  /** Keyed by tile id: an unrefreshed dashboard has every tile and no results. */
  results: Record<string, TileResultRow>;
  /** Its ref was deleted: it opens with its last rows, and refreshes nothing until moved. */
  ref_gone: boolean;
  /** Tiles that no longer compile. `available: false` means unchecked, not unbroken. */
  checks: { available: boolean; reason: string; broken: { tile_id: string; title: string; errors: string[] }[] };
}

export interface RefreshOutcome {
  ok: boolean;
  status: string;
  run_id: string;
  error: string;
  tiles: {
    tile_id: string;
    title: string;
    ok: boolean;
    errors: string[];
    warnings: string[];
    row_count: number;
    degraded: string;
  }[];
}

// --- agents -------------------------------------------------------------------

/** `ok` is whether the folder is a runnable Agent, decided server-side. */
export interface AgentSummary {
  name: string;
  title: string;
  description: string;
  /** The ref it was made on, from agent.yml. */
  ref: string;
  phases: string[];
  ok: boolean;
  errors: string[];
  warnings: string[];
  chat_id: string;
}

/** A Phase's contract, as `phase.yml` declares it. */
export interface PhaseSpec {
  dir_name: string;
  number: number;
  review: "required" | "none";
  tools: string[];
  inputs: { kind: "reference" | "working"; path: string }[];
  outputs: string[];
}

export interface AgentDetail extends AgentSummary {
  phases_detail: PhaseSpec[];
  files: string[];
  graph: AgentGraph;
}

/** The canvas: every block is a phase folder and every edge one declared input — drawn as a
 *  connector when an earlier phase writes it, written in the reading block otherwise. Drawn as
 *  sent — which block may feed which (`feeds`) and whether an input is allowed (`problem`) are
 *  the server's answers, never recomputed here. */
export interface AgentGraph {
  phases: GraphPhase[];
  edges: GraphEdge[];
  /** About the agent as a whole; a block's own errors are on the block. */
  errors: string[];
  warnings: string[];
  /** Why the order cannot change now — a run going or paused. Empty when it can. */
  held: string[];
}

/** Inserting or moving a phase. `at` is the 1-based position it ends up at. */
export interface Restructure {
  op: "insert" | "move";
  phase?: string;
  at?: number;
  name?: string;
}

/** What a `Restructure` will do, in full; `refused` non-empty means it will do nothing. */
export interface Proposal {
  order: string[];
  renames: { old: string; new: string }[];
  created: string;
  rewritten: string[];
  refused: string[];
}

export interface GraphPhase {
  /** The folder name, e.g. `01_pull`. */
  id: string;
  number: number;
  title: string;
  purpose: string;
  errors: string[];
  warnings: string[];
  /** False when phase.yml did not parse: the block is drawn, with its errors and no connectors. */
  parsed: boolean;
  review?: "required" | "none";
  tools?: string[];
  queries?: string[];
  scripts?: string[];
  outputs?: { file: string; may_be_empty: boolean }[];
  /** The blocks an output of this one may be wired into. */
  feeds: string[];
}

/** One declared input: exactly one of the two. */
export type PhaseInput = { working: string } | { reference: string };

/** A connector drawn on the canvas: the inputs it adds to the reading phase. */
export interface PhaseChange {
  connect: PhaseInput[];
}

export interface GraphEdge {
  id: string;
  /** `brief`, a phase folder, or `ref:<path>`. Empty when the input names no block. */
  source: string;
  target: string;
  /** The output port's file, `brief.md`, or the reference's path. */
  file: string;
  kind: "working" | "reference";
  /** The input as written in phase.yml. */
  path: string;
  /** Why the contract refuses this input; empty when it is allowed. */
  problem: string;
}

/** From the Phase's folder as it is now; `title`/`purpose` are the first heading and
 *  paragraph of its CONTEXT.md. */
export interface PhasePlan {
  review: "required" | "none";
  tools: string[];
  inputs: { kind: "reference" | "working"; path: string }[];
  outputs: string[];
  may_be_empty: string[];
  /** Prepared with the Agent: query files in queries/, scripts beside phase.yml. */
  queries: string[];
  scripts: string[];
  title: string;
  purpose: string;
}

/** `outputs` is what it declared and produced; `output`/`scratch` are what is on disk. */
export interface RunPhase {
  dir_name: string;
  status: "pending" | "running" | "done" | "failed" | "stale";
  started_at: number;
  ended_at: number;
  error: string;
  outputs: string[];
  output: string[];
  scratch: string[];
  /** Null when the Phase was renamed or removed since this run began. */
  plan: PhasePlan | null;
}

export interface RunSummary {
  id: string;
  agent: string;
  status: "running" | "paused" | "done" | "failed";
  current: string;
  /** A Gate is the only pause `run.json` holds; an approval lives on the live stream. */
  waiting: "" | "gate";
  started_at: number;
  ended_at: number;
  error: string;
  phase_count: number;
}

export interface RunDetail extends Omit<RunSummary, "phase_count"> {
  phases: RunPhase[];
  brief: string;
  /** The one Phase whose output may be edited now (only at its Gate), or "". */
  editable: string;
}
