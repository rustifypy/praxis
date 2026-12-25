import type { DeploymentRow } from "../deployment";
import { healthOf } from "../deployment";
import type { JobState } from "../warehouses";
import { IconButton } from "./Button";

/** Setup's sections, in the order someone meets them: connect, shape, share, and where it runs. */
export const SECTIONS = [
  { id: "warehouses", label: "Warehouses", blurb: "What praxis reads, and how to reach it" },
  { id: "model", label: "Model", blurb: "The cubes and views every question goes through" },
  { id: "assistant", label: "Assistant", blurb: "The language model, and the limits it works within" },
  { id: "access", label: "Access", blurb: "These tools for other clients, over MCP" },
  { id: "deployment", label: "Deployment", blurb: "Where the semantic layer and sandbox run" },
] as const;

export type Section = (typeof SECTIONS)[number]["id"];

/** `#setup/<section>/<rest>`, with an unknown section read as the first. */
export function setupRoute(hash: string): { section: Section; rest: string } {
  const [section = "", ...rest] = hash.slice("#setup/".length).split("/");
  const known = SECTIONS.find((s) => s.id === section);
  return {
    section: known ? known.id : "warehouses",
    rest: decodeURIComponent(rest.join("/")),
  };
}

export const setupHash = (section: Section, rest = "") =>
  `#setup/${section}${rest ? `/${encodeURIComponent(rest)}` : ""}`;

/** What each section owes, or "" when nothing: the nav's dot and the rail's, asked once. */
export function owed(
  source: DeploymentRow | null,
  job: JobState | null,
): Partial<Record<Section, string>> {
  if (!source) return {};
  const pending = Object.keys(source.pending_apply).length;
  const health = healthOf(source);
  return {
    warehouses:
      job && !job.done
        ? "a build is running"
        : pending
          ? `${pending} ${pending === 1 ? "change" : "changes"} to apply`
          : source.warehouses.some((w) => w.removing || w.last_check.status === "failed")
            ? "a warehouse needs attention"
            : "",
    assistant: source.steps.find((step) => step.id === "model")?.done
      ? ""
      : "no language model answers",
    deployment: source.store_error
      ? "the model store is not answering"
      : health.tone === "bad"
        ? "the semantic layer reports a problem"
        : "",
  };
}

/** Setup's own column, where Chat has its list. Folded, it is a strip holding the way back, so
 *  a page as wide as the model editor can have the room; the rail's dot still says what is owed. */
export function SetupNav({
  section,
  owes,
  folded,
  onFold,
  onSelect,
}: {
  section: Section;
  owes: Partial<Record<Section, string>>;
  folded: boolean;
  onFold: (folded: boolean) => void;
  onSelect: (section: Section) => void;
}) {
  if (folded) {
    return (
      <nav className="nav folded" aria-label="Setup">
        <IconButton
          name="chevron-right"
          size="sm"
          label="Show Setup's sections"
          onClick={() => onFold(false)}
        />
      </nav>
    );
  }
  return (
    <nav className="nav" aria-label="Setup">
      <header className="nav-head">
        <h2>Setup</h2>
        <IconButton
          name="chevron-left"
          size="sm"
          label="Hide Setup's sections"
          onClick={() => onFold(true)}
        />
      </header>
      <ul className="setup-nav">
        {SECTIONS.map((s) => (
          <li key={s.id}>
            <button
              className={`setup-nav-item ${s.id === section ? "on" : ""}`}
              aria-current={s.id === section}
              onClick={() => onSelect(s.id)}
            >
              <span className="setup-nav-label">
                {s.label}
                {owes[s.id] && <span className="setup-nav-dot" title={owes[s.id]} />}
              </span>
              <span className="setup-nav-blurb">{owes[s.id] || s.blurb}</span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
