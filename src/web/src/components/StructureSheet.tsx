import { useEffect, useState } from "react";

import * as api from "../api";
import { useDismiss } from "../hooks";
import type { AgentGraph, Proposal, Restructure } from "../types";
import { Button } from "./Button";
import { SectionLabel } from "./SectionLabel";

/**
 * Inserting, moving or deleting a phase, shown in full before it happens.
 *
 * A phase's number is its folder name, so each of these renames folders and rewrites every file
 * that names one. The sheet is the server's proposal as it is — the same function that applies
 * the change wrote it — so what is confirmed here is what lands. Deleting asks for the folder name
 * typed out, the way every other irreversible delete in the app does.
 */
export function StructureSheet({
  agent,
  change,
  graph,
  unsaved,
  onCancel,
  onApplied,
}: {
  agent: string;
  change: Restructure;
  graph: AgentGraph;
  /** The file open in the editor with unsaved typing, if any, so the sheet can say it moves. */
  unsaved: string;
  onCancel: () => void;
  onApplied: (proposal: Proposal) => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"model" | "script">("model");
  const [typed, setTyped] = useState("");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useDismiss<HTMLDivElement>(true, onCancel);

  const inserting = change.op === "insert";
  const asked: Restructure = inserting ? { ...change, name, kind } : change;
  const key = JSON.stringify(asked);

  // Asked again as the name is typed, so a taken or malformed name is refused before Apply.
  useEffect(() => {
    if (inserting && !name.trim()) {
      setProposal(null);
      return;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      api
        .proposeStructure(agent, JSON.parse(key) as Restructure)
        .then((answer) => live && (setProposal(answer), setError("")))
        .catch((e: Error) => live && setError(e.message));
    }, 200);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [agent, key, inserting, name]);

  const title = (id: string) => {
    const block = graph.phases.find((phase) => phase.id === id);
    return block?.title || id;
  };
  const was = new Map(proposal?.renames.map((rename) => [rename.new, rename.old]));
  const moving = proposal?.renames.map((rename) => rename.old) ?? [];
  const deleting = change.op === "delete";
  const armed =
    proposal !== null && proposal.refused.length === 0 && (!deleting || typed === change.phase);
  // An unsaved edit to a file this rewrites, or inside a folder this renames or removes.
  const touched =
    unsaved &&
    (proposal?.rewritten.includes(unsaved) ||
      [...moving, proposal?.deleted ?? ""].some(
        (dir) => dir && unsaved.startsWith(`phases/${dir}/`),
      ));

  const apply = async () => {
    setBusy(true);
    try {
      onApplied(await api.restructure(agent, asked));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="modal-scrim">
      <div
        className="modal structure-sheet"
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label="Change the order of phases"
      >
        <h2>
          {inserting
            ? `Add a phase at position ${change.at}`
            : deleting
              ? `Delete ${title(change.phase ?? "")}`
              : `Move ${title(change.phase ?? "")} to position ${change.at}`}
        </h2>

        {inserting && (
          <div className="structure-new">
            <label>
              Name
              <input
                value={name}
                autoFocus
                placeholder="clean_up"
                spellCheck={false}
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <span className="segmented" role="group" aria-label="Kind">
              {(["model", "script"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  className={kind === option ? "on" : ""}
                  aria-pressed={kind === option}
                  onClick={() => setKind(option)}
                >
                  {option === "model" ? "Model" : "Script"}
                </button>
              ))}
            </span>
          </div>
        )}

        <div className="structure-body">
          {error && <p className="inspector-notice">{error}</p>}
          {proposal === null ? (
            !error && <p>{inserting ? "Name the phase to see what changes." : "Working it out…"}</p>
          ) : proposal.refused.length > 0 ? (
            <ul className="structure-refused">
              {proposal.refused.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : (
            <>
              <SectionLabel>The order after</SectionLabel>
              <ol className="structure-order">
                {proposal.order.map((dir) => (
                  <li
                    key={dir}
                    className={dir === proposal.created ? "new" : was.has(dir) ? "moved" : ""}
                  >
                    <code>{dir}</code>
                    {dir === proposal.created ? (
                      <span>new</span>
                    ) : (
                      was.has(dir) && <span>was {was.get(dir)}</span>
                    )}
                  </li>
                ))}
                {proposal.deleted && (
                  <li className="gone">
                    <code>{proposal.deleted}</code>
                    <span>deleted, with every file in it</span>
                  </li>
                )}
              </ol>

              {proposal.disconnects.length > 0 && (
                <>
                  <SectionLabel>Disconnected</SectionLabel>
                  <ul className="structure-files">
                    {proposal.disconnects.map((line) => (
                      <li key={`${line.phase}:${line.path}`}>
                        <code>{line.phase}</code> stops reading <code>{line.path}</code>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {proposal.rewritten.length > 0 && (
                <>
                  <SectionLabel>Rewritten to the new folder names</SectionLabel>
                  <ul className="structure-files">
                    {proposal.rewritten.map((path) => (
                      <li key={path}>
                        <code>{path}</code>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {proposal.mentions.length > 0 && (
                <>
                  <SectionLabel>Still name {proposal.deleted} — edit these by hand</SectionLabel>
                  <ul className="structure-files">
                    {proposal.mentions.map((path) => (
                      <li key={path}>
                        <code>{path}</code>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {proposal.renames.length === 0 && !proposal.created && !proposal.deleted && (
                <p>That is where it already is, so nothing changes.</p>
              )}
              {touched && (
                <p className="inspector-notice">
                  {unsaved} has unsaved changes, and this changes it. Save or discard them first.
                </p>
              )}
            </>
          )}
        </div>

        {deleting && proposal && proposal.refused.length === 0 && (
          <label>
            Type <code>{change.phase}</code> to confirm
            <input
              value={typed}
              autoFocus
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => armed && !touched && e.key === "Enter" && void apply()}
            />
          </label>
        )}

        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={deleting ? "danger" : "primary"}
            disabled={
              busy ||
              !armed ||
              Boolean(touched) ||
              (proposal?.renames.length === 0 && !proposal.created && !proposal.deleted)
            }
            onClick={() => void apply()}
          >
            {busy ? "Working…" : inserting ? "Add phase" : deleting ? "Delete phase" : "Move phase"}
          </Button>
        </footer>
      </div>
    </div>
  );
}
