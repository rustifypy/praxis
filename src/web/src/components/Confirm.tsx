import type { ReactNode } from "react";
import { useState } from "react";

import { useDismiss } from "../hooks";
import { Button } from "./Button";

/** Destructive confirmation: type the word, which a muscle-memory Enter can't do. */
export function Confirm({
  word,
  title,
  children,
  confirmLabel,
  onCancel,
  onConfirm,
}: {
  word: string;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const [typed, setTyped] = useState("");
  const ref = useDismiss<HTMLDivElement>(true, onCancel);
  const armed = typed.trim() === word;

  return (
    <div className="modal-scrim">
      <div className="modal" ref={ref} role="dialog" aria-modal="true" aria-label={title}>
        <h2>{title}</h2>
        <div className="modal-body">{children}</div>

        <label>
          Type <code>{word}</code> to confirm
          <input
            value={typed}
            autoFocus
            spellCheck={false}
            autoComplete="off"
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => armed && e.key === "Enter" && onConfirm()}
          />
        </label>

        <footer>
          <Button onClick={onCancel}>Cancel</Button>
          <Button variant="danger" disabled={!armed} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </footer>
      </div>
    </div>
  );
}

/** A confirmation for losing something recoverable, such as typed text: Enter is fine here,
 *  because what goes is only what was typed since the last save. */
export function Ask({
  title,
  children,
  confirmLabel,
  primary = false,
  onCancel,
  onConfirm,
}: {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  /** For a question whose yes loses nothing, so the button is not drawn as a danger. */
  primary?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const ref = useDismiss<HTMLFormElement>(true, onCancel);

  return (
    <div className="modal-scrim">
      <form
        className="modal"
        ref={ref}
        role="alertdialog"
        aria-modal="true"
        aria-label={title}
        onSubmit={(e) => {
          e.preventDefault();
          onConfirm();
        }}
      >
        <h2>{title}</h2>
        <div className="modal-body">{children}</div>
        <footer>
          <Button onClick={onCancel}>Cancel</Button>
          <Button type="submit" variant={primary ? "primary" : "danger"} autoFocus>
            {confirmLabel}
          </Button>
        </footer>
      </form>
    </div>
  );
}
