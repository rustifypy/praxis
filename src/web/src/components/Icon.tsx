/**
 * Every small glyph in the app, drawn as SVG on one 16-unit grid.
 *
 * Not Unicode glyphs (▸ ⋯ ⓘ ✕): those render from whatever font the platform picks for each
 * code point, with different weights, baselines and widths side by side, and some fall back to a
 * dot. A path is the same on every machine and takes `currentColor` like text does.
 * The rail's larger product icons stay in `Rail.tsx`; these are the ones a control carries.
 */
const PATHS = {
  "chevron-right": "M6 3.5 10.5 8 6 12.5",
  "chevron-down": "M3.5 6 8 10.5 12.5 6",
  "chevron-left": "M10 3.5 5.5 8l4.5 4.5",
  "arrow-left": "M13 8H3m4-4.5L2.5 8 7 12.5",
  "arrow-right": "M3 8h10M9 3.5 13.5 8 9 12.5",
  close: "M4 4l8 8M12 4l-8 8",
  check: "M3 8.5 6.5 12 13 4.5",
  plus: "M8 3v10M3 8h10",
  edit: "M10.5 2.5l3 3L6 13H3v-3l7.5-7.5Z",
  trash: "M2.5 4.5h11M6.5 4.5V3h3v1.5M4 4.5l.7 9h6.6l.7-9",
  refresh: "M13 3v3.5H9.5M3 13V9.5h3.5M12.6 6.5A5 5 0 0 0 3.5 6M3.4 9.5a5 5 0 0 0 9.1.5",
  alert: "M8 2 14.5 13.5h-13L8 2ZM8 6.5v3M8 11.5v.01",
  info: "M8 14.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13ZM8 7.5V11M8 5v.01",
  pause: "M6 3.5v9M10 3.5v9",
  play: "M4.5 3v10L13 8 4.5 3Z",
  stop: "M4 4h8v8H4z",
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  grip: "M6 3.5h.01M10 3.5h.01M6 8h.01M10 8h.01M6 12.5h.01M10 12.5h.01",
  external: "M9.5 2.5h4v4M13.5 2.5 7.5 8.5M11.5 9v4.5h-9v-9H7",
  // A window with its right-hand pane marked: a docked chat.
  "panel-right": "M2.5 3.5h11v9h-11zM10 3.5v9",
} as const;

export type IconName = keyof typeof PATHS;

/** Dots are drawn with a fat round cap, so they take a heavier stroke than lines. */
const DOTTED: ReadonlySet<IconName> = new Set(["more", "grip"]);

export function Icon({
  name,
  size = 14,
  label,
  className = "",
}: {
  name: IconName;
  size?: number;
  /** Only when the icon is the whole of what is said; beside text it is decoration. */
  label?: string;
  className?: string;
}) {
  return (
    <svg
      className={`icon ${className}`.trim()}
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={DOTTED.has(name) ? 2.4 : 1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
