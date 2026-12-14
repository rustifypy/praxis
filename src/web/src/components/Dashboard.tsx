import { useCallback, useEffect, useState } from "react";

import * as api from "../api";
import { ago } from "../hooks";
import type { DashboardDetail, LayoutItem, RefreshOutcome } from "../types";
import { Button, IconButton } from "./Button";
import { Confirm } from "./Confirm";
import { Empty } from "./Empty";
import { Failure } from "./Failure";
import { Menu } from "./Menu";
import { NameDialog } from "./NameDialog";
import { PageHeader } from "./PageHeader";
import { RefChoice } from "./RefChoice";
import { Tile } from "./Tile";

/**
 * No per-tile progress: the refresh is atomic, so a refusal is one banner and tiles keep their
 * old numbers. Each layout change is its own version, so the append-only history is the undo.
 */

export function Dashboard({
  id,
  onListed,
  onDeleted,
  onBack,
}: {
  id: string;
  /** What the sidebar shows of this board changed: its name, or when it was last refreshed. */
  onListed: () => void;
  onDeleted: () => void;
  /** To the grid of dashboards: there is no list beside a board, so this is how to change one. */
  onBack: () => void;
}) {
  const [detail, setDetail] = useState<DashboardDetail | null>(null);
  const [failed, setFailed] = useState("");
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<RefreshOutcome | null>(null);
  const [items, setItems] = useState<LayoutItem[]>([]);
  const [columns, setColumns] = useState(2);
  const [refused, setRefused] = useState("");
  const [undo, setUndo] = useState<{ columns: number; items: LayoutItem[] } | null>(null);
  // Draggable only while armed, so charts keep hover targets and text stays selectable.
  const [armed, setArmed] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    setFailed("");
    try {
      setDetail(await api.dashboard(id));
    } catch (err) {
      setFailed(String(err));
    }
  }, [id]);

  useEffect(() => {
    setOutcome(null);
    setUndo(null);
    void load();
  }, [load]);

  // A local copy so a drop lands before the round trip; deleted tiles would fail validation.
  useEffect(() => {
    if (!detail) return;
    const live = new Set(detail.tiles.map((t) => t.id));
    setItems(detail.layout.items.filter((i) => live.has(i.tile)));
    setColumns(detail.layout.columns);
  }, [detail]);

  async function refresh() {
    setBusy(true);
    setOutcome(null);
    try {
      const result = await api.refreshDashboard(id);
      setOutcome(result);
      // Reload even if refused: the checks may have changed.
      await load();
      onListed();
    } catch (err) {
      setFailed(String(err));
    } finally {
      setBusy(false);
    }
  }

  if (failed && !detail)
    return (
      <div className="page-body">
        <Button variant="link" onClick={onBack}>
          All dashboards
        </Button>
        <Failure what="this dashboard" error={failed} onRetry={() => void load()} />
      </div>
    );
  if (!detail) return <Empty>Loading…</Empty>;

  const brokenBy = new Map(detail.checks.broken.map((b) => [b.tile_id, b.errors]));
  const byId = new Map(detail.tiles.map((t) => [t.id, t]));
  const name = (tile: string) => byId.get(tile)?.title ?? "a tile";

  async function save(next: LayoutItem[], width: number, note: string, remember = true) {
    const before = { columns, items };
    setItems(next);
    setColumns(width);
    setRefused("");
    try {
      await api.saveLayout(id, { columns: width, items: next }, note);
      setUndo(remember ? before : null);
    } catch (err) {
      setItems(before.items);
      setColumns(before.columns);
      setRefused(`Layout not saved — ${err}`);
    }
  }

  function reorder(from: string, to: string) {
    const at = items.findIndex((i) => i.tile === from);
    const target = items.findIndex((i) => i.tile === to);
    if (at < 0 || target < 0 || at === target) return;
    const next = [...items];
    next.splice(target, 0, next.splice(at, 1)[0]);
    void save(next, columns, `moved ${name(from)}`);
  }

  function nudge(tile: string, delta: number) {
    const at = items.findIndex((i) => i.tile === tile);
    const target = at + delta;
    if (at < 0 || target < 0 || target >= items.length) return;
    const next = [...items];
    next.splice(target, 0, next.splice(at, 1)[0]);
    void save(next, columns, `moved ${name(tile)}`);
  }

  function cycleSpan(tile: string) {
    const current = items.find((i) => i.tile === tile);
    if (!current) return;
    const span = (current.span % columns) + 1;
    const next = items.map((i) => (i.tile === tile ? { ...i, span } : i));
    void save(next, columns, `${name(tile)} across ${span} of ${columns}`);
  }

  function setWidth(width: number) {
    // Clamped here, or every narrowing would be rejected for a span wider than the board.
    void save(
      items.map((i) => ({ ...i, span: Math.min(i.span, width) })),
      width,
      `${width} column${width === 1 ? "" : "s"}`,
    );
  }

  return (
    <div className="page dash">
      <PageHeader
        lead={<IconButton name="arrow-left" label="All dashboards" onClick={onBack} />}
        title={detail.title}
        meta={`${detail.tiles.length} tile${detail.tiles.length === 1 ? "" : "s"} · ${
          detail.run ? `refreshed ${ago(detail.run.started_at)}` : "never refreshed"
        }`}
        actions={
          <>
            <RefChoice
              value={detail.ref}
              locked={detail.tiles.length > 0}
              onChange={async (ref) => {
                await api.rebindDashboard(detail.id, ref);
                // Read again: a board moved off a deleted ref has its tiles checked on the new one.
                await load();
                onListed();
              }}
            />
            {undo && (
              <Button
                variant="subtle"
                onClick={() => void save(undo.items, undo.columns, "undo", false)}
              >
                Undo
              </Button>
            )}
            {detail.tiles.length > 0 && (
              <select
                className="dash-select"
                value={columns}
                aria-label="Columns"
                onChange={(e) => setWidth(Number(e.target.value))}
              >
                {Array.from({ length: detail.max_columns }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n} column{n === 1 ? "" : "s"}
                  </option>
                ))}
              </select>
            )}
            <Button
              variant="primary"
              onClick={() => void refresh()}
              disabled={busy || detail.tiles.length === 0 || detail.ref_gone}
              title={detail.ref_gone ? "Its ref was deleted — move it to another first" : undefined}
            >
              {busy ? "Refreshing…" : "Refresh"}
            </Button>
            <Menu
              label="Dashboard actions"
              items={[
                { label: "Rename", onSelect: () => setRenaming(true) },
                { label: "Delete dashboard", danger: true, onSelect: () => setDeleting(true) },
              ]}
            />
          </>
        }
      />

      <div className="page-body">
        {failed && <div className="dash-banner bad">{failed.replace(/^Error:\s*/, "")}</div>}
        {refused && <div className="dash-banner bad">{refused}</div>}

        {detail.ref_gone ? (
          <div className="dash-banner bad">
            The ref this dashboard was made on, <code>{detail.ref}</code>, was deleted.
            {detail.run && " The numbers below are from its last refresh."} Choose another ref
            above; its tiles are checked against that one before the next refresh.
          </div>
        ) : !detail.checks.available && (
          <div className="dash-banner muted">
            Cannot check the tiles right now — {detail.checks.reason}. The numbers below are from
            the last refresh.
          </div>
        )}

        {detail.checks.broken.length > 0 && (
          <div className="dash-banner bad">
            {detail.checks.broken.length} tile
            {detail.checks.broken.length === 1 ? "" : "s"} no longer compile against the served
            model, so the whole dashboard cannot be refreshed until they are fixed or removed. Ask
            in chat to fix them.
          </div>
        )}

        {outcome && !outcome.ok && (
          <div className="dash-banner bad">
            <strong>Refresh refused — nothing was executed.</strong>
            {outcome.error && <div>{outcome.error}</div>}
            {outcome.tiles
              .filter((t) => !t.ok)
              .map((t) => (
                <div key={t.tile_id}>
                  {t.title}: {t.errors.join("; ")}
                </div>
              ))}
          </div>
        )}

        {busy && <div className="dash-progress" role="status" aria-label="Refreshing" />}

        {detail.tiles.length === 0 ? (
          <Empty title="No tiles yet">
            Ask in chat: run a query you want to keep, then say “save that to the {detail.title}{" "}
            dashboard”.
          </Empty>
        ) : (
          <div
            className="dash-grid"
            style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}
          >
            {items.map((item) => {
              const tile = byId.get(item.tile);
              // A layout version can name a tile deleted since.
              if (!tile) return null;
              return (
                <div
                  key={item.tile}
                  className={`dash-cell${armed === item.tile ? " lifted" : ""}${
                    over === item.tile ? " over" : ""
                  }`}
                  style={{ gridColumn: `span ${Math.min(item.span, columns)}` }}
                  draggable={armed === item.tile}
                  onDragStart={(e) => {
                    // Firefox will not start a drag without a payload.
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("text/plain", item.tile);
                  }}
                  onDragEnd={() => {
                    setArmed(null);
                    setOver(null);
                  }}
                  onDragOver={(e) => {
                    // Guarded on `armed` so a file dragged over the page never lights a tile up.
                    if (!armed || armed === item.tile) return;
                    e.preventDefault();
                    e.dataTransfer.dropEffect = "move";
                    setOver(item.tile);
                  }}
                  onDragLeave={() => setOver((cur) => (cur === item.tile ? null : cur))}
                  onDrop={(e) => {
                    e.preventDefault();
                    const from = armed;
                    setArmed(null);
                    setOver(null);
                    if (from) reorder(from, item.tile);
                  }}
                >
                  <Tile
                    tile={tile}
                    result={detail.results[tile.id]}
                    broken={brokenBy.get(tile.id)}
                    degraded={detail.results[tile.id]?.degraded}
                    span={item.span}
                    columns={columns}
                    onGrab={() => setArmed(item.tile)}
                    onRelease={() => setArmed((cur) => (cur === item.tile ? null : cur))}
                    onNudge={(delta) => nudge(item.tile, delta)}
                    onSpan={() => cycleSpan(item.tile)}
                  />
                </div>
              );
            })}
          </div>
        )}
      </div>

      {renaming && (
        <NameDialog
          title="Rename the dashboard"
          initial={detail.title}
          confirmLabel="Rename"
          onCancel={() => setRenaming(false)}
          onSave={async (title) => {
            await api.renameDashboard(id, title);
            setRenaming(false);
            onListed();
            await load();
          }}
        />
      )}
      {deleting && (
        <Confirm
          word="delete"
          title={`Delete ${detail.title}?`}
          confirmLabel="Delete dashboard"
          onCancel={() => setDeleting(false)}
          onConfirm={async () => {
            setDeleting(false);
            await api.deleteDashboard(id);
            onDeleted();
          }}
        >
          <p>
            Its {detail.tiles.length} tile{detail.tiles.length === 1 ? "" : "s"} and their layout
            history go with it.
          </p>
        </Confirm>
      )}
    </div>
  );
}
