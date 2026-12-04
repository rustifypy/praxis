import "@xyflow/react/dist/base.css";

import {
  Background,
  BackgroundVariant,
  Controls,
  type Edge,
  Handle,
  MarkerType,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
} from "@xyflow/react";
import { useMemo, useRef, useState } from "react";

import type { AgentGraph, GraphPhase, RunDetail, RunPhase } from "../types";
import { Icon } from "./Icon";
import { took } from "./RunStory";
import { PHASE_STATE } from "./Status";

/** A run drawn over the agent: each block's status in it, and where it is now. */
export type RunOverlay = { detail: RunDetail; busy: boolean };

/**
 * An agent as blocks and connectors, drawn from `graph` and nothing else.
 *
 * Positions are computed every render and never stored: the order is the folder numbering, so a
 * layout someone could arrange would be a second statement of it that disagrees with the first.
 * Dragging a phase along the row is therefore not moving a block but asking to renumber the
 * folders — the drop proposes a move, and the block snaps back until the server has made it.
 * What is drawn — which connector exists, whether it is refused, which block it leaves from — is
 * the server's answer; this file only decides where it goes.
 */
export default function AgentCanvas({
  graph,
  selected,
  onSelect,
  onConnect,
  onMove,
  onInsert,
  run,
}: {
  graph: AgentGraph;
  selected: string;
  onSelect: (id: string) => void;
  /** A connector drawn from `source` (a phase, `brief` or `ref:<path>`) onto phase `target`.
   *  Which file it carries is the caller's question, since a phase may write several. */
  onConnect?: (source: string, target: string) => void;
  /** A phase dropped at 1-based position `at`. */
  onMove?: (phase: string, at: number) => void;
  /** The "+" at the end of the row: a new phase at `at`. */
  onInsert?: (at: number) => void;
  /** Run mode: the same blocks, read-only, each saying how it went in this run. */
  run?: RunOverlay;
}) {
  // A run going or paused runs the folders by name, so the order is not this canvas's to change.
  const held = graph.held.length > 0;
  const { nodes, edges } = useMemo(() => {
    const drawn = layout(graph, selected, held || run ? "" : "Add a phase at the end", run);
    const at = graph.phases.length + 1;
    for (const node of drawn.nodes) if (node.type === "add") node.data.onAdd = () => onInsert?.(at);
    return drawn;
  }, [graph, selected, held, onInsert, run]);
  const selects = new Map(nodes.map((node) => [node.id, node.data.select]));
  const [drag, setDrag] = useState<{ id: string; x: number } | null>(null);

  // Where a dragged phase would land: the phases it is now to the right of, by centre.
  const row = nodes.filter((node) => node.type === "phase");
  const landing = (id: string, x: number) =>
    row.filter((node) => node.id !== id && node.position.x < x).length;
  let drawn = nodes;
  if (drag) {
    const others = row.filter((node) => node.id !== drag.id);
    const at = landing(drag.id, drag.x);
    const x =
      at < others.length
        ? others[at].position.x - GAP / 2
        : (others.at(-1)?.position.x ?? 0) + SIZE.phase.w + GAP / 2;
    const marker: Node<Data> = {
      id: "drop",
      type: "drop",
      position: { x: x - 1, y: -SIZE.phase.h / 2 - 12 },
      data: { select: "", selected: false },
      selectable: false,
      draggable: false,
    };
    drawn = [
      ...nodes.map((node) =>
        node.id === drag.id
          ? { ...node, position: { ...node.position, x: drag.x }, className: "canvas-dragging" }
          : node,
      ),
      marker,
    ];
  }

  const frame = useRef<HTMLDivElement>(null);

  // Where a connector may be dropped. Phase to phase is the server's `feeds`, never "is it to the
  // right": that is `contract.may_read`, asked once, on the server. The brief and a reference
  // may feed any phase, and nothing connects twice.
  const allowed = (from: string | null, to: string | null) => {
    const source = (from ?? "").replace(/^gate:/, "");
    const target = graph.phases.find((block) => block.id === to);
    if (!target || target.kind === null || source === target.id) return false;
    if (source === "brief" || source.startsWith("ref:")) {
      return !graph.edges.some((edge) => edge.source === source && edge.target === target.id);
    }
    return graph.phases.find((block) => block.id === source)?.feeds.includes(target.id) ?? false;
  };

  return (
    <div className="canvas" ref={frame}>
      <ReactFlow
        // Mounted afresh when the blocks change, so it fits what is there now: a gate or a new
        // phase widens the row, and an old viewport would leave the end of it off-screen.
        key={nodes
          .filter((node) => node.type !== "reference")
          .map((node) => node.id)
          .join()}
        nodes={drawn}
        edges={drag ? [] : edges}
        nodeTypes={NODE_TYPES}
        onNodeClick={(_, node) => node.data.select && onSelect(node.data.select)}
        // A connector is about the block it feeds, which is where its files are listed.
        onEdgeClick={(_, edge) => onSelect(edge.target)}
        // Keyboard selection: Tab to a block, Enter to select it. Only the selection is taken
        // from a change; positions and removals are not this canvas's to make.
        onNodesChange={(changes) => {
          for (const change of changes) {
            if (change.type === "select" && change.selected && selects.get(change.id)) {
              onSelect(selects.get(change.id) ?? "");
            }
            // Along the row only: a phase is placed by its number, never by where it was dropped.
            if (change.type === "position" && change.position && change.dragging) {
              setDrag({ id: change.id, x: change.position.x });
            }
          }
        }}
        onNodeDragStop={(_, node) => {
          if (!drag || node.id !== drag.id) return setDrag(null);
          const at = landing(drag.id, drag.x) + 1;
          setDrag(null);
          if (at !== graph.phases.findIndex((phase) => phase.id === drag.id) + 1)
            onMove?.(drag.id, at);
        }}
        isValidConnection={(connection) => allowed(connection.source, connection.target)}
        onConnect={(connection) => {
          if (allowed(connection.source, connection.target)) {
            onConnect?.(connection.source.replace(/^gate:/, ""), connection.target);
          }
        }}
        nodesConnectable={!run}
        connectionRadius={40}
        connectionLineStyle={{ stroke: "var(--accent)", strokeWidth: 1.5 }}
        deleteKeyCode={null}
        nodesDraggable={!held && !run}
        edgesFocusable={false}
        // On the Run tab the canvas is one part of a page that scrolls, so the wheel scrolls the
        // page; zooming is the controls or a pinch. Build's canvas fills its pane and keeps it.
        zoomOnScroll={!run}
        preventScrolling={!run}
        // The first view is computed, not fitted: see `opening`.
        onInit={(flow) => {
          const box = frame.current?.getBoundingClientRect();
          if (box) void flow.setViewport(opening(nodes, box.width, box.height));
        }}
        fitViewOptions={FIT}
        minZoom={0.3}
        maxZoom={1.5}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1.2} />
        <Controls showInteractive={false} position="bottom-left" />
      </ReactFlow>
      {held && !run && (
        <p className="canvas-held" role="status" title={graph.held.join("\n")}>
          The order is fixed while a run is going or paused: {graph.held[0]}
        </p>
      )}
    </div>
  );
}

// Sizes the layout places by. The blocks are fixed-size in CSS for the same reason: a block that
// grew with its content would push its connectors off the row they are drawn along.
const SIZE = {
  brief: { w: 128, h: 96 },
  phase: { w: 208, h: 180 },
  gate: { w: 28, h: 28 },
  reference: { w: 176, h: 60 },
  add: { w: 40, h: 40 },
};
const GAP = 72;
// From a gated phase's right edge to its review badge.
const GATE_LEAD = 22;
// Below this the block text cannot be read, so a wide agent is panned rather than shrunk.
const MIN_FIT_ZOOM = 0.7;
const PAD = 32;
// The controls' fit button shows everything, however small: that is what it is asked for.
const FIT = { padding: `${PAD}px`, maxZoom: 1 } as const;

type Data = {
  /** What a click selects: a gate selects the phase it pauses after. */
  select: string;
  selected: boolean;
  phase?: GraphPhase;
  label?: string;
  sub?: string;
  missing?: boolean;
  /** Run mode: how this phase went, and whether the run is in it right now. */
  run?: RunPhase;
  live?: boolean;
  /** Run mode, on a gate: the run is paused here, or has gone past. */
  gate?: "here" | "passed" | "";
  /** The "+" block's label, empty while the order is held. */
  add?: string;
  onAdd?: () => void;
};

/** Left to right in execution order on one row; references below their first reader. */
export function layout(
  graph: AgentGraph,
  selected: string,
  add: string,
  run?: RunOverlay,
): { nodes: Node<Data>[]; edges: Edge[] } {
  const ran = new Map(run?.detail.phases.map((phase) => [phase.dir_name, phase]));
  const current = run?.detail.current ?? "";
  const live = (id: string) => Boolean(run?.busy) && current === id;
  const nodes: Node<Data>[] = [];
  // Order along the row decides how a connector is routed, so it is kept beside the positions.
  const column = new Map<string, number>();
  const place = (id: string, kind: keyof typeof SIZE, x: number, y: number, data: Data) => {
    nodes.push({
      id,
      type: kind,
      position: { x, y },
      data,
      selected: data.selected,
      // A node's own flag wins over the canvas's, so a held order is said here too.
      draggable: kind === "phase" && Boolean(add),
      selectable: kind !== "add",
      ariaLabel:
        kind === "phase" && data.phase
          ? `Phase ${data.phase.number}: ${data.phase.title || data.phase.id}`
          : kind === "gate"
            ? "Review gate"
            : kind === "add"
              ? "Add a phase"
              : kind === "reference"
                ? `Reference ${data.label}`
                : "Brief",
    });
    column.set(id, column.size);
  };

  let x = 0;
  place("brief", "brief", x, -SIZE.brief.h / 2, {
    select: "brief",
    selected: selected === "brief",
    label: "Brief",
    sub: graph.brief.file,
  });
  x += SIZE.brief.w + GAP;

  const gated = new Set<string>();
  for (const phase of graph.phases) {
    place(phase.id, "phase", x, -SIZE.phase.h / 2, {
      select: phase.id,
      selected: selected === phase.id,
      phase,
      run: ran.get(phase.id),
      live: live(phase.id),
    });
    x += SIZE.phase.w + GAP;
    if (phase.review === "required") {
      // A badge on the connector rather than a block of its own: it is a pause between two
      // phases, and a block's worth of width per gate is what shrank the fitted canvas to an
      // unreadable zoom.
      const at = x - GAP + GATE_LEAD;
      gated.add(phase.id);
      // The run waits at this gate when it is paused on the phase after it.
      const following = graph.phases[graph.phases.indexOf(phase) + 1];
      const after = following ? ran.get(following.id) : undefined;
      place(`gate:${phase.id}`, "gate", at, -SIZE.gate.h / 2, {
        select: phase.id,
        selected: selected === phase.id,
        gate: !run
          ? ""
          : run.detail.waiting === "gate" && following?.id === current
            ? "here"
            : after && after.status !== "pending"
              ? "passed"
              : "",
      });
      x += GATE_LEAD + SIZE.gate.w;
    }
  }

  if (add) {
    place("add", "add", x - GAP + 24, -SIZE.add.h / 2, { select: "", selected: false, add });
  }

  // One lane under the row, each under its first reader where there is room and pushed right
  // where there is not: stacked under the phase they were tangled beneath before.
  const lane = SIZE.phase.h / 2 + GAP;
  let free = -Infinity;
  const references = graph.references
    .map((reference) => ({
      reference,
      reader: nodes.find((node) => node.id === reference.read_by[0]),
    }))
    .filter((entry) => entry.reader)
    .sort((a, b) => a.reader!.position.x - b.reader!.position.x);
  for (const { reference, reader } of references) {
    const left = Math.max(reader!.position.x + (SIZE.phase.w - SIZE.reference.w) / 2, free);
    free = left + SIZE.reference.w + 24;
    place(reference.id, "reference", left, lane, {
      select: reference.id,
      selected: selected === reference.id,
      label: reference.path,
      missing: !reference.exists,
    });
  }

  // One connector per pair of blocks, however many files cross it: four lines between the same
  // two blocks say less than one labelled "4 files". A gated phase's files leave from its gate,
  // because nothing reads them until someone has.
  const bundles = new Map<
    string,
    { source: string; target: string; files: string[]; kind: string; refused: boolean }
  >();
  for (const edge of graph.edges) {
    if (!edge.source) continue; // names no block: the reading block carries the error instead
    const source = gated.has(edge.source) ? `gate:${edge.source}` : edge.source;
    const key = `${source}→${edge.target}`;
    const bundle = bundles.get(key) ?? {
      source,
      target: edge.target,
      files: [],
      kind: edge.kind,
      refused: false,
    };
    bundle.files.push(edge.file);
    bundle.refused ||= Boolean(edge.problem);
    bundles.set(key, bundle);
  }

  const edges: Edge[] = [...gated].map((id) => ({
    id: `${id}→gate`,
    source: id,
    target: `gate:${id}`,
    sourceHandle: "out",
    targetHandle: "in",
    className: "canvas-edge-gate",
  }));

  for (const [key, bundle] of bundles) {
    const from = column.get(bundle.source) ?? 0;
    const to = column.get(bundle.target) ?? 0;
    const reference = bundle.kind === "reference";
    // Next door runs along the row; anything further goes over the blocks between, and a
    // refused one (reading a later phase) goes under, so it never hides a valid connector.
    const [sourceHandle, targetHandle] = reference
      ? ["out-top", "in-bottom"]
      : to === from + 1
        ? ["out", "in"]
        : to < from
          ? ["out-bottom", "in-bottom"]
          : ["out-top", "in-top"];
    const brief = bundle.source === "brief" && bundle.files.length === 1;
    edges.push({
      id: key,
      source: bundle.source,
      target: bundle.target,
      sourceHandle,
      targetHandle,
      type: "smoothstep",
      // Each further hop rides a little higher, so two long connectors don't draw as one.
      pathOptions: { offset: 28 + 10 * Math.max(0, Math.abs(to - from) - 2), borderRadius: 10 },
      label: reference ? undefined : brief ? "brief" : plural(bundle.files.length, "file"),
      animated: live(bundle.target),
      className: [
        "canvas-edge",
        reference && "canvas-edge-reference",
        bundle.refused && "canvas-edge-refused",
        // In a run, what has been handed on is drawn solid and what has not is quieter.
        run &&
          !reference &&
          bundle.source !== "brief" &&
          !["done", "stale"].includes(ran.get(bundle.source.replace("gate:", ""))?.status ?? "") &&
          "canvas-edge-waiting",
        (bundle.target === selected || bundle.source.replace("gate:", "") === selected) &&
          "canvas-edge-lit",
      ]
        .filter(Boolean)
        .join(" "),
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: bundle.refused ? "var(--bad)" : "var(--faint)",
      },
    } as Edge);
  }

  return { nodes, edges };
}

/**
 * The first view. Not `fitView`: a fit held at `MIN_FIT_ZOOM` centres the row and cuts off both
 * ends, and an agent is read from its brief. So a row that fits is centred, and one that does
 * not starts at the left edge with the rest a drag away. Bounds come from the layout's own
 * sizes, which are the blocks' sizes, so nothing waits on the canvas measuring them.
 */
function opening(nodes: Node<Data>[], width: number, height: number) {
  const sized = nodes.filter((node) => node.type && node.type in SIZE);
  const right = (node: Node<Data>) => node.position.x + SIZE[node.type as keyof typeof SIZE].w;
  const bottom = (node: Node<Data>) => node.position.y + SIZE[node.type as keyof typeof SIZE].h;
  const box = {
    x: Math.min(...sized.map((node) => node.position.x)),
    y: Math.min(...sized.map((node) => node.position.y)),
    w: Math.max(...sized.map(right)) - Math.min(...sized.map((node) => node.position.x)),
    h: Math.max(...sized.map(bottom)) - Math.min(...sized.map((node) => node.position.y)),
  };
  const room = { w: width - 2 * PAD, h: height - 2 * PAD };
  const zoom = Math.min(1, Math.max(MIN_FIT_ZOOM, Math.min(room.w / box.w, room.h / box.h)));
  return {
    zoom,
    x: box.w * zoom <= room.w ? (width - box.w * zoom) / 2 - box.x * zoom : PAD - box.x * zoom,
    y: (height - box.h * zoom) / 2 - box.y * zoom,
  };
}

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

/** Every block has the same six handles, so a connector's route is chosen by name above. */
function Ports() {
  // A connector is drawn from the right port onto a block's left one, and only that way round.
  // The top and bottom handles exist for routing and are never grabbed.
  return (
    <>
      <Handle
        type="target"
        position={Position.Left}
        id="in"
        className="canvas-port canvas-port-in"
        isConnectableStart={false}
      />
      <Handle
        type="target"
        position={Position.Top}
        id="in-top"
        className="canvas-port-hidden"
        isConnectable={false}
      />
      <Handle
        type="target"
        position={Position.Bottom}
        id="in-bottom"
        className="canvas-port-hidden"
        isConnectable={false}
      />
      <Handle
        type="source"
        position={Position.Right}
        id="out"
        className="canvas-port canvas-port-out"
        isConnectableEnd={false}
      />
      <Handle
        type="source"
        position={Position.Top}
        id="out-top"
        className="canvas-port-hidden"
        isConnectable={false}
      />
      <Handle
        type="source"
        position={Position.Bottom}
        id="out-bottom"
        className="canvas-port-hidden"
        isConnectable={false}
      />
    </>
  );
}

function PhaseBlock({ data }: NodeProps<Node<Data>>) {
  const phase = data.phase!;
  const outputs = phase.outputs ?? [];
  const broken = phase.errors.length > 0;
  const kind = phase.kind === "model" ? "Model" : phase.kind === "script" ? "Script" : "Broken";
  const run = data.run;
  const status = run && (data.live ? "running" : run.status);
  const tools = [
    ...(phase.tools ?? []),
    ...(phase.script ? [phase.script] : []),
    ...(phase.queries?.length || phase.scripts?.length
      ? [`${(phase.queries?.length ?? 0) + (phase.scripts?.length ?? 0)} prepared`]
      : []),
  ];
  return (
    <div
      className={[
        "canvas-block canvas-phase",
        data.selected && "on",
        broken && !run && "broken",
        status && `run-${status}`,
      ]
        .filter(Boolean)
        .join(" ")}
      style={{ width: SIZE.phase.w, height: SIZE.phase.h }}
      title={phase.purpose || undefined}
    >
      <Ports />
      <span className={`canvas-kind canvas-kind-${phase.kind ?? "broken"}`}>
        {phase.kind === "script" ? (
          <CodeIcon />
        ) : phase.kind === "model" ? (
          <SparkIcon />
        ) : (
          <AlertIcon />
        )}
        {String(phase.number).padStart(2, "0")} · {kind}
        {broken && !run && (
          <span className="canvas-flag">{plural(phase.errors.length, "problem")}</span>
        )}
        {status && <span className={`canvas-status canvas-status-${status}`} aria-hidden />}
      </span>
      <span className="canvas-title">{phase.title || phase.id}</span>
      {tools.length > 0 && (
        <span className="canvas-chips">
          {tools.map((tool) => (
            <span key={tool} className="canvas-chip">
              {tool}
            </span>
          ))}
        </span>
      )}
      {/* Two lines at most, so the foot is never pushed off: the rest are in the panel. */}
      {outputs.slice(0, outputs.length > 2 ? 1 : 2).map((output) => (
        <span
          key={output.file}
          className={`canvas-file${run?.output.includes(output.file) ? " landed" : ""}`}
        >
          <Icon name={run?.output.includes(output.file) ? "check" : "arrow-right"} size={11} />{" "}
          {output.file}
        </span>
      ))}
      {outputs.length > 2 && <span className="canvas-file">+{outputs.length - 1} more</span>}
      <span className="canvas-foot">
        {status && run
          ? `${status === "running" ? "Running…" : PHASE_STATE[run.status].word}${
              run.started_at > 0 && status !== "running" ? ` · ${took(run)}` : ""
            }`
          : phase.kind === null
            ? "phase.yml does not parse"
            : phase.review === "required"
              ? "Pauses for review"
              : "Runs straight on"}
      </span>
    </div>
  );
}

function BriefBlock({ data }: NodeProps<Node<Data>>) {
  return (
    <div
      className={`canvas-block canvas-brief${data.selected ? " on" : ""}`}
      style={{ width: SIZE.brief.w, height: SIZE.brief.h }}
    >
      <Ports />
      <span className="canvas-kind">
        <DocIcon />
        Start
      </span>
      <span className="canvas-title">{data.label}</span>
      <span className="canvas-file">{data.sub}</span>
    </div>
  );
}

function GateBlock({ data }: NodeProps<Node<Data>>) {
  const said =
    data.gate === "here"
      ? "Waiting for your review: the run is paused here"
      : data.gate === "passed"
        ? "Reviewed: the run went on past here"
        : "Review: the run pauses here so someone can read and edit what the phase wrote";
  return (
    <div
      className={`canvas-gate${data.selected ? " on" : ""}${data.gate ? ` gate-${data.gate}` : ""}`}
      style={{ width: SIZE.gate.w, height: SIZE.gate.h }}
      title={said}
      aria-label={said}
    >
      <Ports />
      {data.gate === "passed" ? <Icon name="check" size={12} /> : <PauseIcon />}
    </div>
  );
}

function ReferenceBlock({ data }: NodeProps<Node<Data>>) {
  return (
    <div
      className={`canvas-block canvas-reference${data.selected ? " on" : ""}${data.missing ? " broken" : ""}`}
      style={{ width: SIZE.reference.w, height: SIZE.reference.h }}
    >
      <Ports />
      <span className="canvas-kind">
        <BookIcon />
        Reference
        {data.missing && <span className="canvas-flag">missing</span>}
      </span>
      <span className="canvas-file canvas-file-strong">{data.label}</span>
    </div>
  );
}

/** Where a dragged phase would land. */
function DropMarker() {
  return <div className="canvas-drop" style={{ height: SIZE.phase.h + 24 }} />;
}

/** The end of the row, where n8n puts its "+". Inserting anywhere else is in the block panel. */
function AddBlock({ data }: NodeProps<Node<Data>>) {
  return (
    <button
      type="button"
      className="canvas-add nodrag"
      style={{ width: SIZE.add.w, height: SIZE.add.h }}
      title={data.add}
      aria-label={data.add}
      onClick={() => data.onAdd?.()}
    >
      <PlusIcon />
    </button>
  );
}

function PlusIcon() {
  return (
    <svg {...icon} width={16} height={16}>
      <path d="M8 3v10M3 8h10" />
    </svg>
  );
}

const NODE_TYPES = {
  brief: BriefBlock,
  phase: PhaseBlock,
  gate: GateBlock,
  reference: ReferenceBlock,
  add: AddBlock,
  drop: DropMarker,
};

const icon = {
  width: 13,
  height: 13,
  viewBox: "0 0 16 16",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

function SparkIcon() {
  return (
    <svg {...icon}>
      <path d="M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3M3.4 3.4l2 2M10.6 10.6l2 2M3.4 12.6l2-2M10.6 5.4l2-2" />
    </svg>
  );
}

function CodeIcon() {
  return (
    <svg {...icon}>
      <path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5" />
    </svg>
  );
}

function DocIcon() {
  return (
    <svg {...icon}>
      <path d="M4 1.5h5l3 3v10H4zM9 1.5v3h3" />
    </svg>
  );
}

function BookIcon() {
  return (
    <svg {...icon}>
      <path d="M2.5 3h4A1.5 1.5 0 0 1 8 4.5V14a1 1 0 0 0-1-1H2.5zM13.5 3h-4A1.5 1.5 0 0 0 8 4.5V14a1 1 0 0 1 1-1h4.5z" />
    </svg>
  );
}

function PauseIcon() {
  return (
    <svg {...icon} strokeWidth={2}>
      <path d="M6 4v8M10 4v8" />
    </svg>
  );
}

function AlertIcon() {
  return (
    <svg {...icon}>
      <path d="M8 2 14.5 13.5h-13zM8 6.5v3.5M8 12v.01" />
    </svg>
  );
}
