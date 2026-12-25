/**
 * The deployment: its addresses, what it serves, and what is owed a re-run of the hand-over.
 */

import { json } from "./api";
import type { SetupStep } from "./assistant";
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

/** What adding or editing a warehouse answers: the only place a password it was given is
 *  written. */
export interface Handover {
  key: string;
  /** Lines for the `x-cube-env` block of the semantic compose file. */
  lines: string[];
  /** The warehouse's whole block changes (a new driver), not only these lines. */
  replace: boolean;
  /** The data sources line, when the warehouse was added; null for an edit. */
  datasources: string | null;
  /** The whole file, for the first warehouse only. */
  compose?: string;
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
  /** Every one of the wizard's `steps`: whether it is still owed. */
  onboarded: boolean;
  /** The wizard's steps, each done by what is true now — the one rule the rail reads too. */
  steps: SetupStep[];
  /** What a chat, a dashboard and a build use when they name no ref. */
  default_ref: string;
  /** Warehouses changed since the running deployment was last checked against them. */
  pending_apply: Record<string, Pending>;
  warehouses: WarehouseRow[];
  /** What each pending warehouse's lines should read, passwords left as `""  # fill in`. */
  compose_lines: Record<string, string[]>;
  /** What `CUBEJS_DATASOURCES` should read. */
  compose_datasources: string;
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
export async function deployment(): Promise<DeploymentRow | null> {
  const row = await json<DeploymentRow | null>("/api/onboarding/deployment");
  settle(row);
  return row;
}

export type Service = "semantic" | "sandbox";

/** A download, not a fetch: it carries the deployment's secrets, which should never land in
 *  the DOM. Every warehouse password in it is blank: the portal has none. */
export const composeUrl = (service: Service) => `/api/onboarding/deployment/${service}/compose`;

/**
 * Hand-overs answered on this page, by warehouse. The server writes a password into its answer
 * once and keeps nothing, so this is the only copy: it lives as long as the page and is never
 * written anywhere. A reload falls back to `compose_lines`, with the passwords blank.
 */
const given = new Map<string, Handover>();

/** The variable a line sets. */
const named = (line: string) => line.slice(0, line.indexOf(":"));

/** Hold an answer. An edit to a warehouse whose earlier hand-over is still unapplied folds into
 *  it, line by line, so the block typed before — its password included — is not lost. */
export function remember(handover: Handover | null | undefined) {
  if (!handover) return;
  const before = given.get(handover.key);
  if (!before || handover.replace) {
    given.set(handover.key, handover);
    return;
  }
  const changed = new Map(handover.lines.map((line) => [named(line), line]));
  const kept = before.lines.map((line) => changed.get(named(line)) ?? line);
  const added = handover.lines.filter((line) => !before.lines.some((b) => named(b) === named(line)));
  given.set(handover.key, { ...before, lines: [...kept, ...added] });
}

/** Forget what the running deployment has been told: a later edit starts from nothing. */
function settle(row: DeploymentRow | null) {
  for (const key of given.keys()) if (!row?.pending_apply[key]) given.delete(key);
}

export const handoverOf = (key: string) => given.get(key);

/** The first warehouse's whole file, password included, if this page was given it. */
export const oneTimeCompose = () => [...given.values()].find((h) => h.compose)?.compose ?? "";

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
export async function applied(): Promise<DeploymentRow> {
  const row = (await post("/api/onboarding/deployment/applied")) as DeploymentRow;
  settle(row);
  return row;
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
