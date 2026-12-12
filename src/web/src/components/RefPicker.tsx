import { useState } from "react";

import { useDismiss } from "../hooks";
import type { RefInfo, Refs } from "../sources";
import { Badge } from "./Badge";
import { Button } from "./Button";
import { Icon } from "./Icon";

const BIN = (
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.6"
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="M4 7h16" />
    <path d="M9.5 7V4.8h5V7" />
    <path d="M6.2 7l.8 12.2a1.6 1.6 0 0 0 1.6 1.5h6.8a1.6 1.6 0 0 0 1.6-1.5L17.8 7" />
    <path d="M10.3 11v6M13.7 11v6" />
  </svg>
);

/** A ref's label, falling back to its name: the name is what the store and a URL use. */
export const labelOf = (ref: RefInfo | undefined, name: string) => ref?.label || name;

/**
 * Which ref of the model you are on, and its state. Every ref is edited the same way; the chip
 * says which is the default, since that is what chats, dashboards and builds use. Delete is per
 * row, since the ref worth dropping is usually one you are not on; main and the default are
 * never offered (the server refuses both too).
 */
export function RefPicker({
  refs,
  on,
  busy,
  onSwitch,
  onCreate,
  onDelete,
  onMakeDefault,
  onRejected,
}: {
  refs: Refs | null;
  on: string;
  busy: boolean;
  onSwitch: (ref: string) => void;
  onCreate: () => void;
  /** The parent asks what uses it, confirms, and makes the call. */
  onDelete: (ref: string) => void;
  onMakeDefault: (ref: string) => void;
  /** Open a model a build could not install, read-only. */
  onRejected: (ref: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const panel = useDismiss<HTMLDivElement>(open, () => setOpen(false));
  const current = refs?.refs.find((r) => r.name === on);
  const full = refs ? refs.refs.length >= refs.max_refs : false;
  const choose = (then: () => void) => () => {
    setOpen(false);
    then();
  };

  return (
    <div className="ref" ref={panel}>
      <Button
        className="ref-button"
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={busy}
        title="Which ref of the model you are editing"
        onClick={() => setOpen(!open)}
      >
        <span className="ref-name">{labelOf(current, on)}</span>
        {current?.default && <Badge variant="chip">default</Badge>}
        {current?.dirty && (
          <Badge variant="chip" tone="accent">
            unsaved
          </Badge>
        )}
        <Icon name="chevron-down" className="ref-caret" />
      </Button>

      {open && (
        <div className="ref-panel" role="menu">
          {refs?.refs.map((r) => (
            /* A row, not one button: it holds two buttons, and buttons can't nest. */
            <div className="ref-row" key={r.name}>
              <Button
                role="menuitem"
                className={r.name === on ? "on" : undefined}
                onClick={choose(() => r.name !== on && onSwitch(r.name))}
              >
                <span className="ref-name">{labelOf(r, r.name)}</span>
                {r.label && r.label !== r.name && <small>{r.name}</small>}
                {r.default && <Badge variant="chip">default</Badge>}
                {r.dirty && (
                  <Badge variant="chip" tone="accent">
                    unsaved
                  </Badge>
                )}
              </Button>
              {r.name !== "main" && !r.default && (
                <Button
                  icon
                  size="sm"
                  className="ref-delete"
                  aria-label={`Delete ref ${r.name}`}
                  title={`Delete ref ${r.name}`}
                  onClick={choose(() => onDelete(r.name))}
                >
                  {BIN}
                </Button>
              )}
            </div>
          ))}

          <div className="ref-sep" />
          {current && !current.default && (
            <Button role="menuitem" onClick={choose(() => onMakeDefault(on))}>
              Make {labelOf(current, on)} the default…
            </Button>
          )}
          <Button
            role="menuitem"
            disabled={full}
            title={full ? `At most ${refs?.max_refs} refs — delete one first` : undefined}
            onClick={choose(onCreate)}
          >
            New ref…
            {full && <small>at most {refs?.max_refs}</small>}
          </Button>

          {refs && refs.rejected.length > 0 && (
            <>
              <div className="ref-sep" />
              <p className="ref-heading">Builds Cube refused</p>
              {refs.rejected.map((name) => (
                <Button key={name} role="menuitem" onClick={choose(() => onRejected(name))}>
                  <span className="ref-name">{name}</span>
                  <small>read-only</small>
                </Button>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
