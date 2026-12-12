import type { Impact } from "../sources";

/** The saved queries a change would newly break, with the nearest surviving names. */
export function BrokenList({ impact }: { impact: Impact }) {
  return (
    <ul className="editor-broken">
      {impact.broken.map((b) => (
        <li key={`${b.kind}:${b.where}:${b.title}`}>
          Tile <strong>{b.title}</strong> ({b.where}) reads{" "}
          {b.members.map((m, i) => (
            <span key={m}>
              {i > 0 && ", "}
              <code>{m}</code>
              {b.nearest[m]?.length ? ` — closest: ${b.nearest[m].join(", ")}` : ""}
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}
