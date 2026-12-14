import { useEffect, useState } from "react";

import * as api from "../refs";
import type { Refs } from "../refs";
import { labelOf } from "./RefPicker";

/**
 * Which ref a chat, a board or an Agent is on: a choice while it is empty, a label after. Each is
 * made on one ref and keeps it, because an answer, a tile or a prepared query was checked against
 * that ref's model. The one exception is a ref deleted since: then this is a warning with the
 * choice again, whatever it holds, since nothing can be asked where it is.
 * Nothing at all with one ref, so a deployment that never made a second one looks as it did.
 */
export function RefChoice({
  value,
  locked,
  onChange,
}: {
  /** The ref's name, or `""` for something not made yet, which starts on the default. */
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

  if (!refs) return null;
  const shown = value || refs.default;
  const named = refs.refs.find((r) => r.name === shown);
  const choose = async (ref: string) => {
    setError("");
    try {
      await onChange(ref);
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  };
  const options = refs.refs.map((r) => (
    <option key={r.name} value={r.name}>
      {labelOf(r, r.name)}
      {r.default ? " (default)" : ""}
    </option>
  ));

  if (!named) {
    return (
      <label className="ref-choice gone">
        <span>
          <code>{shown}</code> was deleted — move to
        </span>
        <select
          className="dash-select"
          value=""
          aria-label="Which ref to move to"
          onChange={(e) => void choose(e.target.value)}
        >
          <option value="" disabled>
            Choose a ref…
          </option>
          {options}
        </select>
        {error && <span className="ref-hint">{error}</span>}
      </label>
    );
  }
  if (refs.refs.length < 2) return null;
  if (locked) {
    return (
      <span className="ref-choice locked" title="Fixed once it holds anything">
        on {labelOf(named, shown)}
      </span>
    );
  }
  return (
    <label className="ref-choice">
      <span>Asks</span>
      <select
        className="dash-select"
        value={shown}
        aria-label="Which ref it asks"
        title={error || "Fixed once it holds anything"}
        onChange={(e) => void choose(e.target.value)}
      >
        {options}
      </select>
      {error && <span className="ref-hint">{error}</span>}
    </label>
  );
}
