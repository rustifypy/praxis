import { type ReactNode, useState } from "react";

import type { AgentGraph, PhaseChange } from "../types";

import { Badge } from "./Badge";
import { Button } from "./Button";
import { Empty } from "./Empty";
import { SectionLabel } from "./SectionLabel";

/** A connector dropped from a phase that writes several files: which of them it carries. */
export type Pending = { source: string; target: string };

/**
 * The block selected on the canvas, said in full: what it is, what it reads and from where, what
 * it writes and who reads that.
 *
 * It reads and does not edit. An Agent changes in the agent chat or by a gesture on the canvas;
 * the one change made here finishes a gesture — which files a connector drawn from a phase that
 * writes several carries. Mounted afresh per block and per drawn connector (the caller keys it),
 * so a half-ticked choice never follows the selection, or a cancelled connector, elsewhere.
 */
export function AgentInspector({
  graph,
  selected,
  pending,
  notice,
  busy,
  onOpen,
  onChange,
  onCancelPending,
}: {
  graph: AgentGraph;
  selected: string;
  pending: Pending | null;
  /** The last refusal, verbatim. */
  notice: string;
  busy: boolean;
  onOpen: (path: string) => void;
  onChange: (phase: string, change: PhaseChange) => Promise<boolean>;
  onCancelPending: () => void;
}) {
  const [picked, setPicked] = useState<string[]>([]);
  const phase = graph.phases.find((block) => block.id === selected);

  if (phase) {
    const folder = `phases/${phase.id}`;
    const reads = graph.edges.filter((edge) => edge.target === phase.id);
    // Inputs are what earlier phases hand on — what the connectors carry. The brief and the
    // Agent's own files are given to the block itself, the brief first.
    const given = (edge: (typeof reads)[number]) =>
      edge.kind === "reference" || edge.source === "brief";
    const working = reads.filter((edge) => !given(edge));
    const references = reads
      .filter(given)
      .sort(
        (a, b) => Number(b.source === "brief") - Number(a.source === "brief"),
      );
    const readers = graph.edges.filter((edge) => edge.source === phase.id);
    const outputs = phase.outputs ?? [];
    const change = (body: PhaseChange) => onChange(phase.id, body);
    const last = graph.phases.indexOf(phase) === graph.phases.length - 1;
    // The files a pending connector could carry: what its source writes that this does not read.
    const source =
      pending?.target === phase.id
        ? graph.phases.find((b) => b.id === pending.source)
        : undefined;
    const offered = (source?.outputs ?? [])
      .map((output) => output.file)
      .filter(
        (file) =>
          !reads.some(
            (edge) => edge.source === source?.id && edge.file === file,
          ),
      );

    return (
      <div className="inspector">
        <section className="inspector-head">
          <span className="inspector-kind">
            Phase {String(phase.number).padStart(2, "0")}
            {!phase.parsed && " · phase.yml does not parse"}
          </span>
          <h3>{phase.title || phase.id}</h3>
          <code>{folder}/</code>
          {phase.purpose && <p>{phase.purpose}</p>}
        </section>

        {notice && (
          <section>
            <p className="inspector-notice" role="alert">
              {notice}
            </p>
          </section>
        )}

        {source && (
          <section className="inspector-pending">
            <SectionLabel>
              Connect {name(source.id, graph)} to this phase
            </SectionLabel>
            {offered.length === 0 ? (
              <p>This phase already reads every file {source.id} writes.</p>
            ) : (
              offered.map((file) => (
                <label key={file} className="inspector-line">
                  <input
                    type="checkbox"
                    checked={picked.includes(file)}
                    onChange={(e) =>
                      setPicked(
                        e.target.checked
                          ? [...picked, file]
                          : picked.filter((f) => f !== file),
                      )
                    }
                  />
                  <code>{file}</code>
                </label>
              ))
            )}
            <div className="inspector-buttons">
              <Button
                size="sm"
                variant="primary"
                disabled={busy || picked.length === 0}
                onClick={async () => {
                  const connect = picked.map((file) => ({
                    working: `${source.id}/output/${file}`,
                  }));
                  if (await change({ connect })) {
                    setPicked([]);
                    onCancelPending();
                  }
                }}
              >
                Connect {picked.length || ""}
              </Button>
              <Button size="sm" variant="subtle" onClick={onCancelPending}>
                Cancel
              </Button>
            </div>
          </section>
        )}

        {(phase.errors.length > 0 || phase.warnings.length > 0) && (
          <section>
            <ul className="inspector-problems">
              {phase.errors.map((line) => (
                <li key={line} className="bad">
                  {line}
                </li>
              ))}
              {phase.warnings.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </section>
        )}

        {working.length > 0 && (
          <section>
            <SectionLabel count={working.length}>Inputs</SectionLabel>
            {/* Named by where each comes from, and refused in the contract's own words. */}
            {working.map((edge) => (
              <div
                key={edge.id}
                className={`inspector-line${edge.problem ? " bad" : ""}`}
                title={edge.problem || undefined}
              >
                <Badge variant="pill" tone={edge.problem ? "bad" : "default"}>
                  {edge.source ? edge.source.slice(0, 2) : "?"}
                </Badge>
                <code>{edge.file}</code>
                {edge.problem && (
                  <span className="inspector-aside">{edge.problem}</span>
                )}
              </div>
            ))}
          </section>
        )}

        {outputs.length > 0 && (
          <section>
            <SectionLabel count={outputs.length}>Outputs</SectionLabel>
            {outputs.map((output) => (
              <div key={output.file} className="inspector-line">
                <code>{output.file}</code>
                {output.may_be_empty && (
                  <span
                    className="muted"
                    title="No rows is a correct answer here rather than a failed phase"
                  >
                    may be empty
                  </span>
                )}
                <span className="inspector-aside">
                  {readers.some((edge) => edge.file === output.file)
                    ? `→ ${readers
                        .filter((edge) => edge.file === output.file)
                        .map((edge) => name(edge.target, graph))
                        .join(", ")}`
                    : "read by nothing yet"}
                </span>
              </div>
            ))}
          </section>
        )}

        {references.length > 0 && (
          <section>
            <SectionLabel count={references.length}>Guidance</SectionLabel>
            {references.map((edge) => (
              <div
                key={edge.id}
                className={`inspector-line${edge.problem ? " bad" : ""}`}
                title={edge.problem || undefined}
              >
                {edge.source === "brief" ? (
                  <>
                    <Badge variant="pill">Brief</Badge>
                    <code>brief.md</code>
                  </>
                ) : (
                  <>
                    <code>{edge.path.replace(`${folder}/`, "")}</code>
                    <Button variant="link" onClick={() => onOpen(edge.path)}>
                      Open
                    </Button>
                  </>
                )}
                {edge.problem && (
                  <span className="inspector-aside">{edge.problem}</span>
                )}
              </div>
            ))}
          </section>
        )}

        {phase.queries?.length || phase.scripts?.length ? (
          <section>
            <SectionLabel
              count={
                (phase.queries?.length ?? 0) + (phase.scripts?.length ?? 0)
              }
            >
              Prepared
            </SectionLabel>
            {phase.queries?.map((file) => (
              <FileLine
                key={file}
                tag="query"
                onOpen={() => onOpen(`${folder}/queries/${file}`)}
              >
                {file}
              </FileLine>
            ))}
            {phase.scripts?.map((file) => (
              <FileLine
                key={file}
                tag="script"
                onOpen={() => onOpen(`${folder}/${file}`)}
              >
                {file}
              </FileLine>
            ))}
          </section>
        ) : null}

        {phase.parsed && (
          <section>
            <SectionLabel>Settings</SectionLabel>
            <Row label="Review">
              {/* The runner never pauses after the last phase: there is nothing to hold back. */}
              <span
                className={
                  phase.review === "required" && !last
                    ? "inspector-warn"
                    : "muted"
                }
              >
                {last
                  ? "Last phase: the run simply ends here"
                  : phase.review === "required"
                    ? "Pauses for review"
                    : "Runs straight on"}
              </span>
            </Row>
            <Row label="Tools">
              {phase.tools?.length ? (
                phase.tools.map((tool) => (
                  <Badge key={tool} variant="pill">
                    {tool}
                  </Badge>
                ))
              ) : (
                <span className="muted">
                  None: it writes from what it reads
                </span>
              )}
            </Row>
          </section>
        )}

        <section>
          <SectionLabel>Files</SectionLabel>
          <div className="inspector-order">
            <Button size="sm" onClick={() => onOpen(`${folder}/phase.yml`)}>
              phase.yml
            </Button>
            <Button size="sm" onClick={() => onOpen(`${folder}/CONTEXT.md`)}>
              CONTEXT.md
            </Button>
          </div>
        </section>
      </div>
    );
  }

  return <Empty>Pick a phase to see what it reads and writes.</Empty>;
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="inspector-row">
      <span className="inspector-label">{label}</span>
      <span className="inspector-value">{children}</span>
    </div>
  );
}

function FileLine({
  children,
  tag,
  onOpen,
}: {
  children: ReactNode;
  tag: string;
  onOpen: () => void;
}) {
  return (
    <div className="inspector-line">
      <Badge variant="pill">{tag}</Badge>
      <code>{children}</code>
      <Button variant="link" onClick={onOpen}>
        Open
      </Button>
    </div>
  );
}

function name(id: string, graph: AgentGraph): string {
  const phase = graph.phases.find((block) => block.id === id);
  return phase
    ? `${String(phase.number).padStart(2, "0")} · ${phase.title || phase.id}`
    : id;
}
