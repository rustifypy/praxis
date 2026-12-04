import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { useDismiss } from "../hooks";
import { Icon } from "./Icon";

export interface MenuItem {
  label: string;
  onSelect: () => void;
  /** The reason it is unavailable, shown greyed rather than hiding the item. */
  disabled?: string;
  danger?: boolean;
}

/**
 * An overflow menu. The panel is `fixed` and placed by measurement, as `Info` is: an absolute
 * panel is clipped by whichever scrolling or `overflow: hidden` ancestor its trigger sits in,
 * which is how half of "Edit connection" went missing. It opens below and right-aligned to the
 * trigger, and above when there is no room below.
 */
export function Menu({ items, label = "More actions" }: { items: MenuItem[]; label?: string }) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss<HTMLDivElement>(open, () => setOpen(false));

  useLayoutEffect(() => {
    if (!open) {
      setAt(null);
      return;
    }
    const anchor = button.current?.getBoundingClientRect();
    const box = panel.current?.getBoundingClientRect();
    if (!anchor || !box) return;
    const below = anchor.bottom + 4 + box.height <= window.innerHeight - 8;
    const top = below ? anchor.bottom + 4 : Math.max(8, anchor.top - 4 - box.height);
    const left = Math.max(8, Math.min(anchor.right - box.width, window.innerWidth - box.width - 8));
    setAt({ top, left });
  }, [open]);

  // Into the menu as it appears, so Enter on the trigger leads straight to the first choice.
  useEffect(() => {
    if (at) panel.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
  }, [at]);

  // A fixed panel does not follow its trigger, so it closes on any scroll (captured: inner ones).
  useEffect(() => {
    if (!open) return;
    const close = () => setOpen(false);
    document.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  return (
    <div className="menu" ref={ref}>
      <button
        ref={button}
        type="button"
        className="btn btn-default btn-icon menu-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        title={label}
        onClick={() => setOpen(!open)}
      >
        <Icon name="more" />
      </button>

      {open && (
        <div
          className="menu-panel"
          role="menu"
          ref={panel}
          style={at ? { top: at.top, left: at.left } : { visibility: "hidden" }}
          onKeyDown={(e) => {
            if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
            e.preventDefault();
            const choices = [
              ...(panel.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? []),
            ];
            const here = choices.indexOf(document.activeElement as HTMLButtonElement);
            const step = e.key === "ArrowDown" ? 1 : -1;
            choices[(here + step + choices.length) % choices.length]?.focus();
          }}
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              className={item.danger ? "menu-item danger" : "menu-item"}
              disabled={Boolean(item.disabled)}
              onClick={() => {
                // Back to the trigger first, so a dialog this opens returns focus to it.
                button.current?.focus();
                setOpen(false);
                item.onSelect();
              }}
            >
              <span>{item.label}</span>
              {item.disabled && <small>{item.disabled}</small>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
