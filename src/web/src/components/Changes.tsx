import { Badge } from "./Badge";
import { Button } from "./Button";

/**
 * What has changed on this ref and is not saved. Text not yet in the draft (solid) is
 * browser-only, so Revert is a local undo; draft (hollow) changes are on this machine's server,
 * so Discard puts the file back to what was saved when the draft was opened.
 */
export function Changes({
  unsaved,
  dirty,
  open,
  busy,
  onOpen,
  onRevert,
  onDiscard,
}: {
  unsaved: Set<string>;
  dirty: Set<string>;
  open: string;
  busy: boolean;
  onOpen: (path: string) => void;
  onRevert: (path: string) => void;
  onDiscard: (path: string) => void;
}) {
  const paths = [...new Set([...unsaved, ...dirty])].sort();
  if (!paths.length) return null;

  return (
    <section className="changes">
      <h4>
        Changes <Badge>{paths.length}</Badge>
      </h4>
      {unsaved.size > 0 && (
        <p className="changes-warn">
          {unsaved.size} not yet in the draft — a reload discards{" "}
          {unsaved.size === 1 ? "it" : "them"}.
        </p>
      )}
      <ul>
        {paths.map((path) => (
          <li key={path}>
            <button
              className={`tree-file ${open === path ? "on" : ""}`}
              onClick={() => onOpen(path)}
              title={path}
            >
              <span className={`tree-mark ${unsaved.has(path) ? "dirty" : "staged"}`} aria-hidden />
              <span className="tree-name">{path.slice(path.indexOf("/") + 1)}</span>
            </button>
            {/* One undo only: Discard under unsaved typing would skip past it. */}
            {unsaved.has(path) ? (
              <Button variant="subtle" size="sm" className="undo" disabled={busy} onClick={() => onRevert(path)}>
                Revert
              </Button>
            ) : (
              <Button variant="subtle" size="sm" className="undo" disabled={busy} onClick={() => onDiscard(path)}>
                Discard
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
