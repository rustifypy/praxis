/**
 * The model as it is served on each ref, the refs themselves, their files and the editor chat.
 */

import { json, streamTurn } from "./api";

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
  /** Its warehouse's key, "" for a name outside every warehouse. */
  warehouse: string;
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

const post = (path: string, body?: unknown) =>
  json(path, { method: "POST", body: JSON.stringify(body ?? {}) });

/** The compiled model for one ref; blank is the default ref. */
/** "5 cubes, 2 views, 22 of 27 described": one ref's counts, as every header says them. */
export function countsNote(counts: ModelCounts): string {
  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
  return [
    plural(counts.cubes, "cube"),
    plural(counts.views, "view"),
    counts.described >= counts.members
      ? "all described"
      : `${counts.described} of ${counts.members} described`,
  ].join(", ");
}

export const model = (ref = "") =>
  json<ServedModel>(`/api/ide/model?ref=${encodeURIComponent(ref)}`);

// --- refs -----------------------------------------------------------------------------

/** What would be left without a ref, counted so deleting one can say so first. */
/** What was made on a ref. Deleting or deploying it warns about the boards and Agents by name;
 *  none of it moves when the ref is deleted. */
export interface RefUses {
  chats: number;
  /** The titles of the dashboards made on it. */
  boards: string[];
  /** Agents whose agent.yml names it. */
  agents: string[];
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
/** A ref's draft; `dirty`/`deleted` are against what was saved when it was opened. */
export interface ModelFiles {
  ref: string;
  editable: boolean;
  files: string[];
  dirty: string[];
  deleted: string[];
  /** The revision the draft was opened from. */
  rev: number;
  /** Someone deployed the ref after this draft was opened. A deploy would be refused. */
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

/** A deploy is refused as `rejected` (the gate or Cube) or `broken` (saved queries, which
 *  `force` deploys past). `deployed` is whether a new revision now exists. */
export interface DeployResult extends CheckResult {
  deployed: boolean;
  kind: string;
  reason: string;
  rev: number;
}

export interface DefaultMove {
  moved: boolean;
  default: string;
}

export interface RefDeletion {
  deleted: boolean;
  uses: RefUses;
  refs?: Refs;
}

const refPath = (ref: string) => `/api/ide/refs/${encodeURIComponent(ref)}`;

export const refs = () => json<Refs>("/api/ide/refs");

/** A new ref is a copy of `from` (blank: the default) and is related to nothing afterwards. */
/** What a new ref copies: everything, whole warehouses, or one warehouse's cubes and views. */
export type Selection = "everything" | "warehouses" | "entities";

export interface NewRef {
  name: string;
  label?: string;
  description?: string;
  from?: string;
  selection?: Selection;
  warehouses?: string[];
  entities?: string[];
}

export const createRef = (body: NewRef) => post("/api/ide/refs", body) as Promise<Refs>;

/** A ref's cubes and views by warehouse. `needs` is every entity one names, transitively, so
 *  "what is missing" is a set difference and the rule stays on the server. */
export interface Selectable {
  ref: string;
  warehouses: {
    key: string;
    label: string;
    entities: { name: string; kind: "cube" | "view"; needs: string[] }[];
  }[];
}

export const selectable = (ref: string) => json<Selectable>(`${refPath(ref)}/selectable`);

/** Without `confirm`, answers what uses the ref and deletes nothing. */
export const deleteRef = (ref: string, confirm = false) =>
  json<RefDeletion>(`${refPath(ref)}?confirm=${confirm}`, { method: "DELETE" });

/** What new chats, dashboards and agents start on. Nothing already made moves. */
export const makeDefault = (ref: string) =>
  post(`${refPath(ref)}/default`) as Promise<DefaultMove>;

/** Deploy the whole draft as the ref's next revision. Cube compiles it on a throwaway ref
 *  first; a 409 is someone else's deploy (or one in progress) and the draft is kept. */
export const deployRef = (ref: string, force = false) =>
  post(`${refPath(ref)}/deploy`, { force }) as Promise<DeployResult>;

/** A model a build could not install, kept read-only at its check ref. */
export const rejectedModel = (ref: string) =>
  json<{ ref: string; files: Record<string, string>; compiled: boolean; compile_error: string }>(
    `${refPath(ref)}/rejected`,
  );

/** Every model file the editor may open on a ref, checked out if it never has been. */
export const modelFiles = (ref: string) =>
  json<ModelFiles>(`/api/ide/files?ref=${encodeURIComponent(ref)}`);

/** One file as the draft holds it, and as its origin does (null for a file the draft added). */
export const modelFile = (path: string, ref: string) =>
  json<{ path: string; ref: string; text: string; origin: string | null }>(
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
