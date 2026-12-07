import { useState } from "react";

import { useDismiss } from "../hooks";
import { Button } from "./Button";

/**
 * Naming or renaming something, in the app's own sheet. `window.prompt` was this once: a browser
 * dialog that looks like neither the app nor the platform, and blocks every other tab's scripts.
 */
export function NameDialog({
  title,
  initial = "",
  label = "Name",
  confirmLabel = "Save",
  onCancel,
  onSave,
}: {
  title: string;
  initial?: string;
  label?: string;
  confirmLabel?: string;
  onCancel: () => void;
  onSave: (name: string) => Promise<void>;
}) {
  const [name, setName] = useState(initial);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useDismiss<HTMLFormElement>(true, onCancel);
  const ready = name.trim() !== "" && name.trim() !== initial.trim();

  const save = async () => {
    if (!ready || busy) return;
    setBusy(true);
    try {
      await onSave(name.trim());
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
