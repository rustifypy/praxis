import { useEffect, useState } from "react";

import * as api from "../refs";
import type { Refs } from "../refs";
import { labelOf } from "./RefPicker";

/**
 * Which ref a chat or a board asks: a choice while it is empty, a label after. Both fix their ref
 * once they hold anything, because an answer or a tile was checked against that ref's model.
 * Nothing at all with one ref, so a deployment that never made a second one looks as it did.
 */
export function RefChoice({
  value,
  locked,
  onChange,
}: {
  /** As stored: `""` follows the default. */
  value: string;
  /** Shown as a label rather than a choice, e.g. once a chat has been asked something. */
  locked: boolean;
  onChange: (ref: string) => Promise<void>;
}) {
  const [refs, setRefs] = useState<Refs | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    void api.refs().then(setRefs).catch(() => setRefs(null));
  }, []);

  if (!refs || refs.refs.length < 2) return null;
  const fallback = refs.refs.find((r) => r.default);
  const named = refs.refs.find((r) => r.name === value);
  const defaultLabel = `Default ref (${labelOf(fallback, refs.default)})`;
  // A ref deleted since this was bound has moved it to the default on the server already.
  const label = value ? labelOf(named, value) : defaultLabel;

  if (locked) {
    return (
      <span className="ref-choice locked" title="Fixed once it holds anything">
        on {label}
      </span>
    );
  }
  return (
    <label className="ref-choice">
      <span>Asks</span>
      <select
        className="dash-select"
        value={value}
        aria-label="Which ref it asks"
        title={error || "Fixed once it holds anything"}
        onChange={async (e) => {
          setError("");
          try {
            await onChange(e.target.value);
          } catch (err) {
            setError(String(err instanceof Error ? err.message : err));
          }
        }}
      >
        <option value="">{defaultLabel}</option>
        {refs.refs.map((r) => (
          <option key={r.name} value={r.name}>
            {labelOf(r, r.name)}
          </option>
        ))}
      </select>
      {error && <span className="ref-hint">{error}</span>}
    </label>
  );
}
