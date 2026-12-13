import type { DeploymentRow } from "../deployment";
import { deploymentName, healthOf, servingNote } from "../deployment";
import { useRefFacts } from "../hooks";
import { RefChoice } from "./RefChoice";

/** What this conversation is querying, in one line; the chip links to Setup's Warehouses.
 *  Its counts are the chat's own ref's, not the deployment's: a chat on a ref holding one
 *  warehouse says one warehouse. */
export function ChatHeader({
  source,
  reading,
  cubeUrl,
  onShowData,
  chatRef,
  asked,
  onRebind,
}: {
  source: DeploymentRow | null;
  /** The open chat's ref as stored, or null before there is one. */
  chatRef: string | null;
  /** Something has been asked, which fixes the ref. */
  asked: boolean;
  onRebind: (ref: string) => Promise<void>;
  /** The connection has not been read yet, which is not the same as there being none. */
  reading: boolean;
  cubeUrl: string;
  onShowData: () => void;
}) {
  const facts = useRefFacts(chatRef);
  if (!source && reading) {
    return (
      <header className="chat-head">
        <span className="src-chip reading" aria-busy="true">
          <span className="health-dot" />
          <span className="src-chip-meta">Checking the connection…</span>
        </span>
      </header>
    );
  }
  if (!source) {
    return (
      <header className="chat-head">
        <button className="src-chip warn" onClick={onShowData}>
          <span className="health-dot warn" />
          <span className="src-chip-name">No warehouse connected</span>
          <span className="src-chip-meta">
            {cubeUrl
              ? `${cubeUrl.replace(/^https?:\/\//, "")} — connect one`
              : "Connect one to ask about it"}
          </span>
        </button>
      </header>
    );
  }

  const health = healthOf(source);
  // The chat's ref, once it is read; a deleted ref has no facts and falls back to the deployment.
  const keys = facts.info?.warehouses;
  const onRef =
    keys && facts.counts
      ? {
          name:
            keys.length === 1
              ? (source.warehouses.find((w) => w.key === keys[0])?.label ?? keys[0])
              : `${keys.length} warehouses`,
          meta: [
            `${facts.counts.cubes} cube${facts.counts.cubes === 1 ? "" : "s"}`,
            `${facts.counts.views} view${facts.counts.views === 1 ? "" : "s"}`,
            facts.counts.described >= facts.counts.members
              ? "all described"
              : `${facts.counts.described} of ${facts.counts.members} described`,
          ].join(", "),
        }
      : null;

  return (
    <header className="chat-head">
      <button className="src-chip" onClick={onShowData} title="Manage the data">
        <span className={`health-dot ${health.tone}`} />
        <span className="src-chip-name">{onRef ? onRef.name : deploymentName(source)}</span>
        <span className="src-chip-meta">{onRef ? onRef.meta : servingNote(source)}</span>
      </button>
      {chatRef !== null && <RefChoice value={chatRef} locked={asked} onChange={onRebind} />}
    </header>
  );
}
