import type { DeploymentRow } from "../deployment";
import { deploymentName, healthOf, servingNote } from "../deployment";
import { RefChoice } from "./RefChoice";

/** What this conversation is querying, in one line; the chip links to Setup's Warehouses. */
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

  return (
    <header className="chat-head">
      <button className="src-chip" onClick={onShowData} title="Manage the data">
        <span className={`health-dot ${health.tone}`} />
        <span className="src-chip-name">{deploymentName(source)}</span>
        <span className="src-chip-meta">{servingNote(source)}</span>
      </button>
      {chatRef !== null && <RefChoice value={chatRef} locked={asked} onChange={onRebind} />}
    </header>
  );
}
