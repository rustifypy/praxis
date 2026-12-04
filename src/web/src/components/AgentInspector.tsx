import { type ReactNode, useState } from "react";

import type { AgentGraph, PhaseChange, PhaseInput, Restructure } from "../types";

import { Badge } from "./Badge";
import { Button } from "./Button";
import { Empty } from "./Empty";
import { Icon } from "./Icon";
import { SectionLabel } from "./SectionLabel";

/** A connector dropped from a phase that writes several files: which of them it carries. */
export type Pending = { source: string; target: string };

/**
 * The block selected on the canvas, said in full and changed in place: what it is, what it reads
 * and from where, what it writes and who reads that.
 *
 * Every change is one request (`onChange`) and the server's refusal comes back in its own words —
 * this panel offers the changes and never decides which are allowed. Mounted afresh per block
 * (the caller keys it), so a half-typed output name never follows the selection elsewhere.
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
  onRestructure,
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
  /** Insert, move or delete — opens the confirm sheet, which says everything it will rename. */
  onRestructure: (change: Restructure) => void;
}) {
  const [newOutput, setNewOutput] = useState("");
  const [script, setScript] = useState<string | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const phase = graph.phases.find((block) => block.id === selected);
  const reference = graph.references.find((block) => block.id === selected);

  if (phase) {
    const folder = `phases/${phase.id}`;
    // What a switch to Script removes from `phase.yml`, named rather than summarised.
    const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
    const dropped = [
      ...(phase.tools?.length ? [`the ${phase.tools.join(" and ")} tools`] : []),
      ...(phase.queries?.length
        ? [count(phase.queries.length, "prepared query", "prepared queries")]
        : []),
      ...(phase.scripts?.length
        ? [count(phase.scripts.length, "prepared script", "prepared scripts")]
        : []),
    ];
    const reads = graph.edges.filter((edge) => edge.target === phase.id);
    const readers = graph.edges.filter((edge) => edge.source === phase.id);
    const outputs = phase.outputs ?? [];
    const empty = outputs.filter((output) => output.may_be_empty).map((output) => output.file);
    const change = (body: PhaseChange) => onChange(phase.id, body);
    // Its position, which is what a move or an insert is said in — not its folder number.
    const place = graph.phases.indexOf(phase) + 1;
    // The files a pending connector could carry: what its source writes that this does not read.
    const source =
      pending?.target === phase.id ? graph.phases.find((b) => b.id === pending.source) : undefined;
    const offered = (source?.outputs ?? [])
      .map((output) => output.file)
      .filter((file) => !reads.some((edge) => edge.source === source?.id && edge.file === file));

    return (
      <div className="inspector">
        <section className="inspector-head">
          <span className="inspector-kind">
            {String(phase.number).padStart(2, "0")} ·{" "}
            {phase.kind === "model"
              ? "Model phase"
              : phase.kind === "script"
                ? "Script phase"
                : "Broken phase"}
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
            <SectionLabel>Connect {name(source.id, graph)} to this phase</SectionLabel>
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
                        e.target.checked ? [...picked, file] : picked.filter((f) => f !== file),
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

        <section>
          <SectionLabel>Settings</SectionLabel>
          <Row label="Kind">
            <span className="segmented" role="group" aria-label="Kind">
              <button
                className={phase.kind === "model" ? "on" : ""}
                aria-pressed={phase.kind === "model"}
                disabled={busy}
                onClick={() => {
                  setScript(null);
                  if (phase.kind !== "model") void change({ kind: "model" });
                }}
              >
                Model
              </button>
              <button
                className={phase.kind === "script" || script !== null ? "on" : ""}
                aria-pressed={phase.kind === "script"}
                disabled={busy}
                onClick={() => {
                  // A script phase needs its file named before it can be one.
                  if (phase.kind !== "script")
                    setScript(phase.scripts?.[0] ?? `${phase.id.replace(/^\d+_/, "")}.py`);
                }}
              >
                Script
              </button>
            </span>
          </Row>
          {script !== null && phase.kind !== "script" && (
            <form
              className="inspector-form"
              onSubmit={async (e) => {
                e.preventDefault();
                const file = script.trim();
                if (await change({ kind: "script", script: file })) {
                  setScript(null);
                  // Started empty if it was not there, so the next thing to do is write it.
                  onOpen(`${folder}/${file}`);
                }
              }}
            >
              <label>
                <span>Runs</span>
                <input
                  value={script}
                  onChange={(e) => setScript(e.target.value)}
                  spellCheck={false}
                />
              </label>
              <p>
                A script phase runs this file and no model.
                {dropped.length > 0 && <> It stops using {dropped.join(", ")}.</>} The file is
                created if it does not exist, and opens next.
              </p>
              <div className="inspector-buttons">
                <Button size="sm" variant="primary" type="submit" disabled={busy || !script.trim()}>
                  Make it a script phase
                </Button>
                <Button size="sm" variant="subtle" type="button" onClick={() => setScript(null)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
          {phase.kind !== null && (
            <Row label="Review">
              <button
                type="button"
                role="switch"
                aria-checked={phase.review === "required"}
                className="inspector-switch"
                aria-label="Pause for review after this phase"
                disabled={busy}
                onClick={() =>
                  void change({ review: phase.review === "required" ? "none" : "required" })
                }
              >
                <span aria-hidden />
              </button>
              <span className={phase.review === "required" ? "inspector-warn" : "muted"}>
                {phase.review === "required" ? "Pauses for review" : "Runs straight on"}
              </span>
            </Row>
          )}
          {phase.kind === "model" && (
            <Row label="Tools">
              {(["query", "python"] as const).map((tool) => {
                const on = phase.tools?.includes(tool) ?? false;
                return (
                  <button
                    key={tool}
                    type="button"
                    className={`inspector-toggle${on ? " on" : ""}`}
                    aria-pressed={on}
                    disabled={busy}
                    onClick={() =>
                      void change({
                        tools: on
                          ? ((phase.tools ?? []).filter((t) => t !== tool) as (
                              "query" | "python"
                            )[])
                          : [...((phase.tools ?? []) as ("query" | "python")[]), tool],
                      })
                    }
                  >
                    {tool}
                  </button>
                );
              })}
            </Row>
          )}
          {phase.kind === "script" && (
            <Row label="Runs">
              <Button variant="link" onClick={() => onOpen(`${folder}/${phase.script}`)}>
                {phase.script}
              </Button>
            </Row>
          )}
        </section>

        {phase.queries?.length || phase.scripts?.length ? (
          <section>
            <SectionLabel>Prepared</SectionLabel>
            {phase.queries?.map((file) => (
              <FileLine key={file} onOpen={() => onOpen(`${folder}/queries/${file}`)}>
                {file}
              </FileLine>
            ))}
            {phase.scripts?.map((file) => (
              <FileLine key={file} onOpen={() => onOpen(`${folder}/${file}`)}>
                {file}
              </FileLine>
            ))}
          </section>
        ) : null}

        {phase.kind !== null && (
          <section>
            <SectionLabel count={reads.length}>Reads</SectionLabel>
            {reads.length === 0 && (
              <p className="muted">
                Nothing yet. Drag from another block's right-hand port onto this one.
              </p>
            )}
            {/* Named by where each comes from, and refused in the contract's own words. */}
            {reads.map((edge) => (
              <div
                key={edge.id}
                className={`inspector-line${edge.problem ? " bad" : ""}`}
                title={edge.problem || undefined}
              >
                <Badge variant="pill" tone={edge.problem ? "bad" : "default"}>
                  {edge.source === "brief"
                    ? "Brief"
                    : edge.kind === "reference"
                      ? "Ref"
                      : edge.source
                        ? edge.source.slice(0, 2)
                        : "?"}
                </Badge>
                <code>{edge.file}</code>
                <button
                  type="button"
                  className="inspector-remove"
                  aria-label={`Stop reading ${edge.path}`}
                  title="Disconnect"
                  disabled={busy}
                  onClick={() =>
                    void change({
                      disconnect: [
                        (edge.kind === "reference"
                          ? { reference: edge.path }
                          : { working: edge.path }) as PhaseInput,
                      ],
                    })
                  }
                >
                  <Icon name="close" size={11} />
                </button>
                {edge.problem && <span className="inspector-aside">{edge.problem}</span>}
              </div>
            ))}

            <SectionLabel count={outputs.length}>Writes</SectionLabel>
            {outputs.map((output) => (
              <div key={output.file} className="inspector-line">
                <code>{output.file}</code>
                <button
                  type="button"
                  className={`inspector-toggle${output.may_be_empty ? " on" : ""}`}
                  aria-pressed={output.may_be_empty}
                  title="Whether no rows is a correct answer rather than a failed phase"
                  disabled={busy}
                  onClick={() =>
                    void change({
                      may_be_empty: output.may_be_empty
                        ? empty.filter((file) => file !== output.file)
                        : [...empty, output.file],
                    })
                  }
                >
                  may be empty
                </button>
                <button
                  type="button"
                  className="inspector-remove"
                  aria-label={`Remove output ${output.file}`}
                  title="Remove"
                  disabled={busy}
                  onClick={() =>
                    void change({
                      outputs: outputs.map((o) => o.file).filter((file) => file !== output.file),
                    })
                  }
                >
                  <Icon name="close" size={11} />
                </button>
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
            <form
              className="inspector-add"
              onSubmit={async (e) => {
                e.preventDefault();
                const file = newOutput.trim();
                if (file && (await change({ outputs: [...outputs.map((o) => o.file), file] }))) {
                  setNewOutput("");
                }
              }}
            >
              <input
                value={newOutput}
                placeholder="new_output.csv"
                aria-label="New output file name"
                spellCheck={false}
                onChange={(e) => setNewOutput(e.target.value)}
              />
              <Button size="sm" type="submit" disabled={busy || !newOutput.trim()}>
                Add output
              </Button>
            </form>
          </section>
        )}

        <section>
          <SectionLabel>Order</SectionLabel>
          {graph.held.length > 0 ? (
            <p>Fixed while a run is going or paused — {graph.held[0]}</p>
          ) : (
            <>
              <div className="inspector-order">
                <Button
                  size="sm"
                  disabled={place === 1}
                  onClick={() => onRestructure({ op: "move", phase: phase.id, at: place - 1 })}
                >
                  <Icon name="arrow-left" size={12} /> Earlier
                </Button>
                <Button
                  size="sm"
                  disabled={place === graph.phases.length}
                  onClick={() => onRestructure({ op: "move", phase: phase.id, at: place + 1 })}
                >
                  Later <Icon name="arrow-right" size={12} />
                </Button>
              </div>
              <div className="inspector-order">
                <Button size="sm" onClick={() => onRestructure({ op: "insert", at: place })}>
                  <Icon name="plus" size={12} /> Add before
                </Button>
                <Button size="sm" onClick={() => onRestructure({ op: "insert", at: place + 1 })}>
                  <Icon name="plus" size={12} /> Add after
                </Button>
              </div>
            </>
          )}
        </section>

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

        {/* Apart from the rest, and last: nothing used every day sits beside it. */}
        {graph.held.length === 0 && (
          <section className="inspector-danger">
            <Button
              size="sm"
              variant="danger"
              onClick={() => onRestructure({ op: "delete", phase: phase.id })}
            >
              <Icon name="trash" size={12} /> Delete this phase
            </Button>
            <p>Shows what it removes and disconnects before anything happens.</p>
          </section>
        )}
      </div>
    );
  }

  if (reference) {
    return (
      <div className="inspector">
        <section className="inspector-head">
          <span className="inspector-kind">Reference</span>
          <h3>
            <code>{reference.path}</code>
          </h3>
          <p>
            Belongs to the agent and is the same on every run. It is placed word for word in the
            prompt of each phase that reads it.
          </p>
        </section>
        {!reference.exists && (
          <section>
            <ul className="inspector-problems">
              <li className="bad">
                {reference.path} is not there, so no phase reading it can run.
              </li>
            </ul>
          </section>
        )}
        <section>
          <SectionLabel>Read by</SectionLabel>
          {reference.read_by.map((id) => (
            <div key={id} className="inspector-line">
              {name(id, graph)}
            </div>
          ))}
        </section>
        {reference.exists && (
          <section className="inspector-actions">
            <Button size="sm" onClick={() => onOpen(reference.path)}>
              Open {reference.path.split("/").pop()}
            </Button>
          </section>
        )}
      </div>
    );
  }

  if (selected === "brief") {
    return (
      <div className="inspector">
        <section className="inspector-head">
          <span className="inspector-kind">Start</span>
          <h3>Brief</h3>
          <p>
            The text a run starts from, written when someone starts it. It is what varies between
            two runs; everything else on this canvas is the same each time.
          </p>
        </section>
        <section>
          <SectionLabel>Read by</SectionLabel>
          {graph.brief.read_by.length === 0 && (
            <p className="muted">No phase reads it, so every run does the same work.</p>
          )}
          {graph.brief.read_by.map((id) => (
            <div key={id} className="inspector-line">
              {name(id, graph)}
            </div>
          ))}
        </section>
      </div>
    );
  }

  return <Empty>Pick a block to see what it reads and writes.</Empty>;
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="inspector-row">
      <span className="inspector-label">{label}</span>
      <span className="inspector-value">{children}</span>
    </div>
  );
}

function FileLine({ children, onOpen }: { children: ReactNode; onOpen: () => void }) {
  return (
    <div className="inspector-line">
      <code>{children}</code>
      <Button variant="link" onClick={onOpen}>
        Open
      </Button>
    </div>
  );
}

function name(id: string, graph: AgentGraph): string {
  const phase = graph.phases.find((block) => block.id === id);
  return phase ? `${String(phase.number).padStart(2, "0")} · ${phase.title || phase.id}` : id;
}
