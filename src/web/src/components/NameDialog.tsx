import { useEffect, useState } from "react";

import { useDismiss } from "../hooks";
import * as refsApi from "../refs";
import type { Refs } from "../refs";
import { Button } from "./Button";
import { labelOf } from "./RefPicker";

/**
 * Naming or renaming something, in the app's own sheet rather than `window.prompt`: a browser
 * dialog that looks like neither the app nor the platform, and blocks every other tab's scripts.
 */
export function NameDialog({
  title,
  initial = "",
  label = "Name",
  confirmLabel = "Save",
  withRef = false,
  onCancel,
  onSave,
}: {
  title: string;
  initial?: string;
  label?: string;
  confirmLabel?: string;
  /** Also ask which ref it is made on, starting on the default. It stays on that ref. */
  withRef?: boolean;
  onCancel: () => void;
  /** `ref` is the one chosen, or `""` without `withRef`. */
  onSave: (name: string, ref: string) => Promise<void>;
}) {
  const [name, setName] = useState(initial);
  const [refs, setRefs] = useState<Refs | null>(null);
  const [onRef, setOnRef] = useState("");

  useEffect(() => {
    if (!withRef) return;
    void refsApi
      .refs()
      .then((found) => {
        setRefs(found);
        setOnRef(found.default);
      })
      .catch(() => setRefs(null));
  }, [withRef]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useDismiss<HTMLFormElement>(true, onCancel);
  const ready = name.trim() !== "" && name.trim() !== initial.trim();

  const save = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      await onSave(name.trim(), onRef);
    } catch (e) {
      setError((e as Error).message || String(e));
      setBusy(false);
    }
  };

  return (
    <div className="modal-scrim">
      <form
        className="modal modal-name"
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <h2>{title}</h2>
        <label>
          {label}
          <input
            value={name}
            autoFocus
            onFocus={(e) => e.currentTarget.select()}
            autoComplete="off"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        {withRef && refs && refs.refs.length > 1 && (
          <label>
            Ref
            <select value={onRef} onChange={(e) => setOnRef(e.target.value)}>
              {refs.refs.map((r) => (
                <option key={r.name} value={r.name}>
                  {labelOf(r, r.name)}
                  {r.default ? " (default)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        {error && <p className="banner bad">{error}</p>}
        <footer>
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={!ready || busy}>
            {busy ? "Saving…" : confirmLabel}
          </Button>
        </footer>
      </form>
    </div>
  );
}
