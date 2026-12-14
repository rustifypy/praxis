import { useEffect, useState } from "react";

import { useDismiss, useRefFacts } from "../hooks";
import { Button } from "./Button";
import { labelOf } from "./RefPicker";

/**
 * Starting a chat: which ref it asks, and what that ref holds — its warehouses, cubes and views —
 * so the choice is made knowing what can be asked. The chat stays on that ref. Its row is still
 * made by the first question, so a chat started and never asked does not land in the list.
 */
export function NewChatDialog({
  onCancel,
  onStart,
}: {
  onCancel: () => void;
  onStart: (ref: string) => void;
}) {
  const [onRef, setOnRef] = useState("");
  const { refs, info, counts, unserved, error } = useRefFacts(onRef || null);
  const sheet = useDismiss<HTMLFormElement>(true, onCancel);

  // Starts on the default once the list arrives.
  useEffect(() => {
    if (refs && !onRef) setOnRef(refs.default);
  }, [refs, onRef]);

  const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

  return (
    <div className="modal-scrim">
      <form
        className="modal modal-name"
        ref={sheet}
        role="dialog"
        aria-modal="true"
        aria-label="New chat"
        onSubmit={(e) => {
          e.preventDefault();
          if (onRef) onStart(onRef);
        }}
      >
        <h2>New chat</h2>
        <div className="modal-body">
          <p>A chat asks one ref's model, and stays on it.</p>
        </div>
        {refs && (
          <label>
            Ref
            <select value={onRef} autoFocus onChange={(e) => setOnRef(e.target.value)}>
              {refs.refs.map((r) => (
                <option key={r.name} value={r.name}>
                  {labelOf(r, r.name)}
                  {r.default ? " (default)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        {info && (
          <dl className="chat-facts" aria-live="polite">
            <div>
              <dt>{info.warehouses.length === 1 ? "Warehouse" : "Warehouses"}</dt>
              <dd>
                {info.warehouses.length}
                {info.warehouses.length > 0 && (
                  <span className="chat-facts-names">{info.warehouses.join(", ")}</span>
                )}
              </dd>
            </div>
            <div>
              <dt>Cubes</dt>
              <dd>{counts ? counts.cubes : "…"}</dd>
            </div>
            <div>
              <dt>Views</dt>
              <dd>{counts ? counts.views : "…"}</dd>
            </div>
          </dl>
        )}
        {counts && (
          <p className="ref-note">
            {plural(counts.members, "member")}, {counts.described} described.
          </p>
        )}
        {unserved && <p className="ref-note">Cube is not serving it right now: {unserved}</p>}
        {error && <p className="banner bad">{error}</p>}
        <footer>
          <Button onClick={onCancel}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!onRef}>
            Start chat
          </Button>
        </footer>
      </form>
    </div>
  );
}
