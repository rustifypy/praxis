/**
 * The deployment: its addresses, what it serves, and what is owed a re-run of the hand-over.
 */

import { json } from "./api";
import type { WarehouseRow } from "./warehouses";

/** From `serving.state`. No "stopped": the portal starts nothing, so it never observes a stop. */
export type ServingState =
  "not deployed" | "unreachable" | "broken" | "empty" | "ok";

const SERVING_NOTE: Record<Exclude<ServingState, "ok">, string> = {
  "not deployed": "not deployed",
  unreachable: "not answering",
  broken: "model not compiling",
  empty: "no model yet",
};

/** A variable the `.env` beside the semantic hand-over must hold: a warehouse's secret, which
 *  the portal stores by name only. */
export interface EnvName {
  name: string;
  /** The warehouse it belongs to. */
  key: string;
  /** Its undecorated setting, e.g. CUBEJS_DB_PASS. */
  setting: string;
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
  /** Every variable the semantic `.env` must hold, by name. */
  env_names: EnvName[];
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

const post = (path: string, body?: unknown) =>
  json(path, { method: "POST", body: JSON.stringify(body ?? {}) });

/** The deployment, or null before the first warehouse has been added. */
export const deployment = () => json<DeploymentRow | null>("/api/onboarding/deployment");

export type Service = "semantic" | "sandbox";

/** A download, not a fetch: it carries the deployment's secrets, which should never land in
 *  the DOM. */
export const composeUrl = (service: Service) => `/api/onboarding/deployment/${service}/compose`;

/**
 * `.env` lines for secrets typed on this page, by variable name. The server answers each once,
 * when it is typed, and keeps only the name, so this map is the only copy: it lives as long as
 * the page and is never written anywhere.
 */
const said = new Map<string, string>();

export function remember(lines: string[] | undefined) {
  for (const line of lines ?? []) said.set(line.slice(0, line.indexOf("=")), line);
}

/** The `.env` for `names`: what was typed here in full, the rest as a name to fill in. */
export function envText(names: EnvName[]): { text: string; blank: number } {
  const lines = names.map((n) => said.get(n.name) ?? `${n.name}=`);
  return { text: lines.join("\n") + "\n", blank: names.filter((n) => !said.has(n.name)).length };
}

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

/** "I've run the hand-over again": forgets removed keys and checks every pending one. */
export const applied = () => post("/api/onboarding/deployment/applied") as Promise<DeploymentRow>;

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
