/**
 * The model's files in its three groups: `cubes/` and `views/`, each by warehouse folder, and
 * `grounding/`, by kind. A solid dot is unsaved text; a hollow one is in the draft but not yet
 * saved to the ref.
 */

import { Badge } from "./Badge";
import { Button } from "./Button";
import { Empty } from "./Empty";

export type GroundingKind = "rules" | "skills" | "certified_queries";

export const GROUNDING_KINDS: { kind: GroundingKind; label: string }[] = [
  { kind: "rules", label: "Rule" },
  { kind: "skills", label: "Skill" },
  { kind: "certified_queries", label: "Certified query" },
];

/** A new grounding file's text: the frontmatter its kind is read by, to be filled in. */
export function newGrounding(kind: GroundingKind, name: string): string {
  if (kind === "rules")
    return `---
name: ${name}
# always: in every prompt. agent_requested: listed by its description, read when it fits.
type: always
description: What this rule is for, in one line.
---
The rule, as you would tell a new analyst.
`;
  if (kind === "skills")
    return `---
name: ${name}
description: Use when asked … — the line the agent decides by.
---
How to answer that kind of question, step by step.
`;
  return `---
name: ${name}
user_request: the phrasings this answers, comma-separated
description: What the query returns.
---
\`\`\`json
{"measures": []}
\`\`\`
`;
}
export function FileTree({
  files,
  open,
  unsaved,
  dirty,
  onOpen,
  warehouses,
  onNew,
  onNewGrounding,
  editable,
}: {
  files: string[];
  open: string;
  unsaved: Set<string>;
  /** In the draft, not yet saved to the ref. */
  dirty: Set<string>;
  onOpen: (path: string) => void;
  /** Where a new view can go: one button, or one per warehouse when there are several. */
  warehouses: string[];
  onNew: (warehouse: string) => void;
  /** A new grounding file of one kind. */
  onNewGrounding: (kind: GroundingKind) => void;
  editable: boolean;
}) {
  const groups: { head: string; prefix: string; blurb: string }[] = [
    { head: "Cubes", prefix: "cubes/", blurb: "One per table. Append-only." },
    { head: "Views", prefix: "views/", blurb: "What a question can reach." },
    {
      head: "Grounding",
      prefix: "grounding/",
      blurb: "What every agent is told about reading this model. Never compiled.",
    },
  ];

  return (
    <div className="tree">
      {groups.map(({ head, prefix, blurb }) => {
        const inGroup = files.filter((path) => path.startsWith(prefix));
        // `cubes/<key>/<name>.yml`; a flat file is outside every warehouse's folder.
        const folderOf = (path: string) => {
          const parts = path.slice(prefix.length).split("/");
          return parts.length > 1 ? parts[0] : "";
        };
        const folders = [...new Set(inGroup.map(folderOf))].sort();
        // Grounding's folders are its kinds, which name what a file is: always shown.
        const titled = prefix === "grounding/" || folders.length > 1 || folders[0] === "";
        return (
          <section className="tree-group" key={prefix}>
            <h4>
              {head} <Badge>{inGroup.length}</Badge>
            </h4>
            <p className="tree-blurb">{blurb}</p>
            <ul>
              {folders.flatMap((folder) => [
                titled && (
                  <li className="tree-folder" key={`folder:${folder}`}>
                    {folder
                      ? `${folder}/`
                      : prefix === "grounding/"
                        ? "not read: not in a kind's folder"
                        : "outside every warehouse"}
                  </li>
                ),
                ...inGroup.filter((path) => folderOf(path) === folder).map((path) => (
                <li key={path}>
                  <button
                    className={`tree-file ${open === path ? "on" : ""}`}
                    onClick={() => onOpen(path)}
                    title={path}
                  >
                    <span
                      className={`tree-mark ${unsaved.has(path) ? "dirty" : dirty.has(path) ? "staged" : ""}`}
                      aria-hidden
                    />
                    <span className="tree-name">{path.split("/").pop()}</span>
                  </button>
                </li>
                )),
              ])}
              {inGroup.length === 0 && <li><Empty tight>none</Empty></li>}
            </ul>
          </section>
        );
      })}

      {editable && (
        <div className="tree-new">
          {[...warehouses].sort().map((key) => (
            <Button key={key} onClick={() => onNew(key)}>
              {warehouses.length > 1 ? `+ View in ${key}` : "+ View"}
            </Button>
          ))}
          {GROUNDING_KINDS.map(({ kind, label }) => (
            <Button key={kind} onClick={() => onNewGrounding(kind)}>
              + {label}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
