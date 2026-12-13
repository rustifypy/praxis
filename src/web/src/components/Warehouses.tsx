import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { ago } from "../hooks";
import * as deploymentApi from "../deployment";
import type { DeploymentRow } from "../deployment";
import { healthOf, servingNote } from "../deployment";
import * as refsApi from "../refs";
import type { Refs } from "../refs";
import * as api from "../warehouses";
import type { JobState, RemovalPlan, TableCache, WarehouseRow } from "../warehouses";
import { ApplyChanges } from "./ApplyChanges";
import { Button } from "./Button";
import { BuildModel } from "./BuildModel";
import { Confirm } from "./Confirm";
import { Empty } from "./Empty";
import { SectionLabel } from "./SectionLabel";
import { Icon } from "./Icon";
import { Info } from "./Info";
import { Menu } from "./Menu";
import { PageHeader } from "./PageHeader";
import { setupHash } from "./SetupNav";
import type { State } from "./Status";
import { StatusBadge } from "./Status";
import { SystemBanners } from "./SystemBanners";
import { WarehouseChanges } from "./WarehouseChanges";
import { settingLabels, warehouseName } from "./WarehouseForm";

/** One word for where a warehouse stands, asked by its row and its page alike. */
function warehouseState(warehouse: WarehouseRow, pending: boolean): State {
  if (warehouse.removing) return { word: "Removal incomplete", tone: "bad" };
  if (pending) return { word: "Not applied", tone: "warn" };
  if (warehouse.last_check.status === "failed") return { word: "Unreachable", tone: "bad" };
  if (warehouse.last_check.status === "running") return { word: "Testing", tone: "accent" };
  if (!warehouse.modelled) return { word: "Not modelled", tone: "default" };
  return { word: "Ready", tone: "ok" };
}

// How long a passing test or a finished Re-read is said beside its button.
const FLASH_MS = 6000;

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * Setup's Warehouses: every warehouse as a row, and one warehouse's own page. What the running
 * deployment owes is one line here and a sheet behind it, because the lines to paste are a task
 * with steps, not a notice to read past.
 */
export function Warehouses({
  source,
  job,
  open,
  onOpen,
  onJob,
  onRefresh,
  onAdd,
  onEdit,
}: {
  source: DeploymentRow;
  job: JobState | null;
  /** The key of the warehouse whose page is shown, or "" for the list. */
  open: string;
  onOpen: (key: string) => void;
  onJob: (job: JobState) => void;
  onRefresh: () => void;
  onAdd: () => void;
  onEdit: (key: string) => void;
}) {
  const [applying, setApplying] = useState(false);

  const health = healthOf(source);
  const busy = Boolean(job && !job.done);
  const pending = Object.keys(source.pending_apply);
  const warehouse = source.warehouses.find((w) => w.key === open);

  const notices = (
    <>
      <SystemBanners source={source} />
      {pending.length > 0 && (
        <div className="banner warn apply-line">
          <span>
            The running semantic layer's compose file is behind on{" "}
            {pending
              .map((key) => (source.pending_apply[key].removed ? `${key} (removed)` : key))
              .join(", ")}
            .
          </span>
          <Button variant="primary" onClick={() => setApplying(true)}>
            Apply {pending.length === 1 ? "the change" : `${pending.length} changes`}…
          </Button>
        </div>
      )}
      {health.tone === "bad" && (
        <p className="banner bad">The semantic layer is answering, but: {health.label}.</p>
      )}
      {source.store_error && (
        <p className="banner bad">
          The model store at <code>{source.store_url || "(none configured)"}</code> is not
          answering, so nothing here can say what the model holds: {source.store_error}
        </p>
      )}
      {applying && (
        <ApplyChanges
          source={source}
          onClose={() => setApplying(false)}
          onApplied={onRefresh}
        />
      )}
    </>
  );

  if (warehouse) {
    return (
      <WarehousePage
        key={warehouse.key}
        warehouse={warehouse}
        pending={Boolean(source.pending_apply[warehouse.key])}
        defaultRef={source.default_ref}
        notices={notices}
        job={job}
        onBack={() => onOpen("")}
        onJob={onJob}
        onRefresh={onRefresh}
        onEdit={() => onEdit(warehouse.key)}
      />
    );
  }

  return (
    <div className="detail setup-page">
      <PageHeader
        title="Warehouses"
        lead={<span className={`health-dot ${health.tone}`} title={source.health.status} />}
        meta={
          <>
            {plural(source.warehouses.length, "warehouse")}
            {` · ${servingNote(source)}`}
          </>
        }
        actions={
          <>
            {/* For a lost file: praxis keeps no password, so this copy leaves each one blank. */}
            <a
              className="btn btn-default"
              href={deploymentApi.composeUrl("semantic")}
              download
              title='Passwords are left as "" to fill in: praxis keeps none'
            >
              Download compose file
            </a>
            <Button variant="primary" disabled={busy} onClick={onAdd}>
              Add warehouse
            </Button>
          </>
        }
      />

      <div className="setup-body">
        {notices}
        <div className="wh-table-wrap">
          <table className="wh-table">
            <thead>
              <tr>
                <th>Warehouse</th>
                <th>Type</th>
                <th>Status</th>
                <th>Model</th>
                <th>Tested</th>
              </tr>
            </thead>
            <tbody>
              {source.warehouses.map((w) => (
                <tr key={w.key} onClick={() => onOpen(w.key)}>
                  <td>
                    <button className="wh-name" onClick={() => onOpen(w.key)}>
                      {w.label}
                    </button>
                    <code className="wh-key">{w.key}</code>
                    {w.description && <span className="wh-desc">{w.description}</span>}
                  </td>
                  <td>{warehouseName(w.driver)}</td>
                  <td>
                    <StatusBadge
                      quiet
                      state={warehouseState(w, Boolean(source.pending_apply[w.key]))}
                    />
                  </td>
                  <td>
                    {w.cubes.length || w.views.length
                      ? `${plural(w.cubes.length, "cube")}, ${plural(w.views.length, "view")}`
                      : "none yet"}
                  </td>
                  <td className="wh-when">
                    {w.last_check.finished_at ? ago(w.last_check.finished_at) : "never"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/** One warehouse: what it is set to, what it holds, and its model — test it, edit it, build
 *  or rebuild it on a ref, or remove it from every ref. */
function WarehousePage({
  warehouse,
  pending,
  defaultRef,
  notices,
  job,
  onBack,
  onJob,
  onRefresh,
  onEdit,
}: {
  warehouse: WarehouseRow;
  pending: boolean;
  defaultRef: string;
  notices: ReactNode;
  job: JobState | null;
  onBack: () => void;
  onJob: (job: JobState) => void;
  onRefresh: () => void;
  onEdit: () => void;
}) {
  const [testing, setTesting] = useState(false);
  // The last test's answer, said once: a pass changes nothing else on the page but "tested
  // just now", which a test a minute earlier already said.
  const [tested, setTested] = useState<api.WarehouseCheck | null>(null);
  useEffect(() => setTested(null), [warehouse.key]);
  useEffect(() => {
    if (!tested) return;
    const shown = window.setTimeout(() => setTested(null), FLASH_MS);
    return () => window.clearTimeout(shown);
  }, [tested]);
  const [error, setError] = useState("");
  const [rebuilding, setRebuilding] = useState(false);
  const [confirmRebuild, setConfirmRebuild] = useState(false);
  const [refs, setRefs] = useState<Refs | null>(null);
  const [target, setTarget] = useState("");
  const [plan, setPlan] = useState<RemovalPlan | null>(null);

  const busy = Boolean(job && !job.done);
  const mine = Boolean(job && job.key === warehouse.key);
  // A finished job of this warehouse's — a Re-read or a build — changes its tables and model.
  const settled = mine && job?.done ? (job.id ?? "") : "";
  const check = warehouse.last_check;
  const step = warehouse.steps as Record<string, { status?: string; error?: string }>;

  useEffect(() => {
    if (rebuilding) void refsApi.refs().then(setRefs).catch(() => setRefs(null));
  }, [rebuilding]);

  const run = async (what: () => Promise<unknown>) => {
    setError("");
    try {
      await what();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  };

  const test = () =>
    run(async () => {
      setTesting(true);
      setTested(null);
      try {
        setTested(await api.checkWarehouse(warehouse.key));
        onRefresh();
      } finally {
        setTesting(false);
      }
    });

  const askRemove = () =>
    run(async () => {
      const answer = await api.removeWarehouse(warehouse.key);
      if ("plan" in answer) setPlan(answer.plan);
    });

  const remove = (confirmed: RemovalPlan) =>
    run(async () => {
      setPlan(null);
      const answer = await api.removeWarehouse(warehouse.key, confirmed.removal_id);
      // A plan again means it changed since it was shown: show the new one.
      if ("plan" in answer) setPlan(answer.plan);
      else onJob(answer.job);
    });

  return (
    <div className="detail setup-page">
      <PageHeader
        title={warehouse.label}
        lead={
          <Button variant="link" className="page-back" onClick={onBack} aria-label="All warehouses">
            ← Warehouses
          </Button>
        }
        status={<StatusBadge quiet state={warehouseState(warehouse, pending)} />}
        meta={
          <>
            {warehouseName(warehouse.driver)} · key <code>{warehouse.key}</code>
            {warehouse.modelled && (
              <>
                {" · "}
                <a href={setupHash("model")} title="Open the model's files">
                  {plural(warehouse.cubes.length, "cube")}, {plural(warehouse.views.length, "view")}
                </a>
              </>
            )}
            {warehouse.refs.length > 0 && ` · on ${warehouse.refs.join(", ")}`}
            {check.finished_at && ` · tested ${ago(check.finished_at)}`}
          </>
        }
        actions={<>
          {warehouse.removing ? (
            <Button
              variant="primary"
              disabled={busy}
              onClick={() =>
                void run(async () => onJob(await api.retryRemoval(warehouse.key)))
              }
            >
              Retry the removal
            </Button>
          ) : (
            <>
              {tested?.status === "ok" && (
                <span className="wh-flash ok" role="status">
                  <Icon name="check" /> Reached
                  {tested.started_at && tested.finished_at
                    ? ` in ${Math.max(0.1, tested.finished_at - tested.started_at).toFixed(1)}s`
                    : ""}
                </span>
              )}
              {tested?.status === "failed" && (
                <span className="wh-flash bad" role="status">
                  <Icon name="alert" /> Could not reach it
                </span>
              )}
              <Button disabled={testing || busy} onClick={() => void test()}>
                {testing ? "Testing…" : "Test connection"}
              </Button>
              {/* Nothing to replace yet, so no warning: building is the next thing to do. Not
                  while pending — Cube is what reads the warehouse, and it has not been told. */}
              {!warehouse.modelled && !rebuilding && (
                <Button
                  variant="primary"
                  disabled={busy || pending}
                  onClick={() => setRebuilding(true)}
                >
                  Build the model
                </Button>
              )}
              <Menu
                label={`${warehouse.label} actions`}
                items={[
                  {
                    label: "Edit the warehouse",
                    onSelect: onEdit,
                    disabled: busy ? "a job is running" : undefined,
                  },
                  ...(warehouse.modelled
                    ? [
                        {
                          label: "Rebuild its model",
                          onSelect: () => setConfirmRebuild(true),
                          disabled: busy ? "a job is running" : undefined,
                        },
                      ]
                    : []),
                  {
                    label: "Remove the warehouse",
                    onSelect: () => void askRemove(),
                    disabled: busy ? "a job is running" : undefined,
                    danger: true,
                  },
                ]}
              />
            </>
          )}
        </>}
      >
      </PageHeader>

      <div className="setup-body">
      {notices}
      {error && <p className="banner bad">{error}</p>}
      {warehouse.removing && (
        <p className="banner bad">
          Removing {warehouse.label} stopped part way: {step.remove?.error || "it did not finish"}.
          Its key is no longer one the model may name, and the hand-over still declares it until
          the removal finishes.
        </p>
      )}
      {!warehouse.removing && step.remove?.status === "error" && (
        <p className="banner warn">The last removal was undone: {step.remove.error}</p>
      )}
      {!pending && check.status === "failed" && (
        <p className="banner bad">
          The last test could not query {warehouse.label}: {check.detail}{" "}
          <Button variant="link" onClick={onEdit}>
            Edit the warehouse
          </Button>
        </p>
      )}

      {/* A build's own panel. A Re-read is said beside its button, and is over in a second. */}
      {(rebuilding || (busy && mine && job?.steps?.join() !== "read")) && (
        <div className="rebuild">
          <div className="panel-head">
            <h4>{warehouse.modelled ? "Rebuild" : "Build"}</h4>
            <Info label={warehouse.modelled ? "About rebuilding" : "About building"}>
              Every stage from scratch: read the warehouse, emit one cube per table, then
              descriptions and views if you ask for them. It is deployed to the ref you choose as one
              new revision, replacing this warehouse's files there and nothing else. There is no
              history to restore from, so hand edits you want to keep belong on another ref.
            </Info>
            <label className="rebuild-ref">
              <span>On</span>
              <select
                value={target}
                disabled={busy}
                onChange={(e) => setTarget(e.target.value)}
              >
                <option value="">the default ref ({defaultRef || "main"})</option>
                {refs?.refs
                  .filter((r) => !r.default)
                  .map((r) => (
                    <option key={r.name} value={r.name}>
                      {r.label}
                    </option>
                  ))}
              </select>
            </label>
            {!busy && (
              <Button variant="link" onClick={() => setRebuilding(false)}>
                Cancel
              </Button>
            )}
          </div>
          <BuildModel
            warehouse={warehouse.key}
            ref={target}
            job={job}
            onJob={onJob}
          />
        </div>
      )}

      <Settings warehouse={warehouse} />
      {warehouse.modelled && !warehouse.removing && (
        <WarehouseChanges warehouse={warehouse.key} settled={settled} busy={busy} />
      )}
      <Tables
        warehouse={warehouse}
        settled={settled}
        busy={busy || pending || warehouse.removing}
        failed={mine && job?.done && job.steps?.join() === "read" ? (job.error ?? "") : ""}
        reread={
          // A read of this warehouse's that finished just now, not one the page found finished.
          mine &&
          job?.done &&
          !job.error &&
          job.steps?.join() === "read" &&
          Date.now() / 1000 - (job.events?.at(-1)?.at ?? 0) < 10
            ? (job.id ?? "")
            : ""
        }
        onReread={() => void run(async () => onJob(await api.runStage(warehouse.key, "read")))}
      />

      {confirmRebuild && (
        <Confirm
          word="rebuild"
          title={`Rebuild ${warehouse.label}'s model?`}
          confirmLabel="Rebuild"
          onCancel={() => setConfirmRebuild(false)}
          onConfirm={() => {
            setConfirmRebuild(false);
            setRebuilding(true);
          }}
        >
          <p>
            This warehouse's files on the ref you pick are rewritten in one deploy, from the
            warehouse as it is now; no other warehouse's files are touched. Its views and
            descriptions are regenerated, so anything hand-written there is replaced, and there is
            no history to bring it back from.
          </p>
          <p>
            Nothing stops serving in the meantime: the new model is compiled on a throwaway ref
            first and only saved if Cube accepts it.
          </p>
        </Confirm>
      )}

      {plan && (
        <Confirm
          word={warehouse.key}
          title={`Remove ${warehouse.label}?`}
          confirmLabel="Remove"
          onCancel={() => setPlan(null)}
          onConfirm={() => void remove(plan)}
        >
          <RemovalSheet plan={plan} />
        </Confirm>
      )}
      </div>
    </div>
  );
}

/** What it is set to. A password is not here because it is nowhere in praxis. */
function Settings({ warehouse }: { warehouse: WarehouseRow }) {
  const secret = new Set(warehouse.secret_keys);
  return (
    <section className="wh-section">
      <SectionLabel as="h3">Settings</SectionLabel>
      <dl className="wh-settings">
        {settingLabels(warehouse.driver, warehouse.set_keys).map(([name, label]) => (
          <div key={name}>
            <dt title={name}>{label}</dt>
            <dd>
              {secret.has(name) ? (
                <span className="wh-secret">in your compose file</span>
              ) : (
                <code>{warehouse.settings[name] ?? ""}</code>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** What the warehouse holds, as the last build read it. Not the model: that is what was made
 *  from it. */
function Tables({
  warehouse,
  settled,
  busy,
  failed,
  reread,
  onReread,
}: {
  warehouse: WarehouseRow;
  settled: string;
  busy: boolean;
  /** Why the last Re-read failed, if it did. */
  failed: string;
  /** The Re-read that just finished, said for a moment beside the button. */
  reread: string;
  onReread: () => void;
}) {
  const [cache, setCache] = useState<TableCache | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api
      .tables(warehouse.key)
      .then(setCache)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [warehouse.key, settled]);
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (!reread) return;
    setFlash(true);
    const shown = window.setTimeout(() => setFlash(false), FLASH_MS);
    return () => window.clearTimeout(shown);
  }, [reread]);

  const read = cache?.read && cache.schemas.length > 0;
  const picked = new Set(cache?.selection.tables ?? []);
  return (
    <section className="wh-section">
      <SectionLabel
        as="h3"
        action={
          <span className="wh-reread">
            {flash ? (
              <span className="wh-flash ok" role="status">
                <Icon name="check" /> Read again
              </span>
            ) : cache?.read_at ? (
              <span className="wh-when">read {ago(cache.read_at)}</span>
            ) : null}
            <Button
              size="sm"
              disabled={busy}
              onClick={onReread}
              title="Read the warehouse's tables again. The model is not changed"
            >
              {busy ? "Working…" : "Re-read"}
            </Button>
          </span>
        }
      >
        Tables
      </SectionLabel>
      {error && <p className="banner bad">{error}</p>}
      {failed && (
        <p className="banner bad">
          The tables could not be read again: {failed}. What is listed is the read before.
        </p>
      )}
      {cache && !read && (
        <Empty title="Not read yet">
          Its tables are read when its model is built, or when you re-read them.
        </Empty>
      )}
      {cache && read && (
        <>
      {cache.notes.map((note) => (
        <p key={note} className="banner warn">
          {note}
        </p>
      ))}
      {cache.schemas.map((schema) => (
        <div key={schema.schema} className="wh-table-wrap">
          <table className="wh-table wh-tables">
            <thead>
              <tr>
                <th>{schema.schema}</th>
                <th>Columns</th>
                <th>Primary key</th>
                <th>References</th>
              </tr>
            </thead>
            <tbody>
              {schema.tables.map((table) => (
                <tr key={table.name} className={picked.size && !picked.has(table.name) ? "dim" : ""}>
                  <td>
                    <code>{table.name}</code>
                    {table.fact && <span className="wh-tag">fact</span>}
                  </td>
                  <td>{table.columns}</td>
                  <td>{table.primary_key.join(", ") || "none"}</td>
                  <td>{table.references.join(", ") || "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {cache.schemas.some((schema) =>
        schema.tables.some((t) => picked.size && !picked.has(t.name)),
      ) && <p className="wh-note">Dimmed tables were not picked for its model.</p>}
      {cache.truncated && <p className="wh-note">The warehouse has more than are listed.</p>}
        </>
      )}
    </section>
  );
}

/** What a removal takes with it, every list the confirm id covers. */
function RemovalSheet({ plan }: { plan: RemovalPlan }) {
  return (
    <div className="removal">
      <p>
        Its cubes and views come off{" "}
        {plan.refs.length ? `every ref holding them: ${plan.refs.join(", ")}` : "no ref — none holds them"}
        . Then the warehouse itself is deleted, and the semantic layer's file must be run again
        without it.
      </p>
      {plan.emptied.length > 0 && (
        <p>
          {plan.emptied.join(", ")} will hold no model at all afterwards. {plan.emptied.length === 1 ? "It is" : "They are"} kept,
          empty.
        </p>
      )}
      {plan.tiles.length > 0 && (
        <>
          <p>These tiles name it and are deleted with it:</p>
          <ul>
            {plan.tiles.map((tile) => (
              <li key={tile.id}>
                <strong>{tile.title}</strong> on {tile.board}
                {tile.already_broken && " (already broken)"}
              </li>
            ))}
          </ul>
        </>
      )}
      {plan.prepared.length > 0 && (
        <>
          <p>These Agents' prepared queries name it. They are left as they are and will fail:</p>
          <ul>
            {plan.prepared.map((query) => (
              <li key={`${query.where}/${query.title}`}>
                <strong>{query.title}</strong> in {query.where}
              </li>
            ))}
          </ul>
        </>
      )}
      {plan.drafts.length > 0 && (
        <p>
          Unsaved edits to its files on {plan.drafts.join(", ")} are discarded with them.
        </p>
      )}
    </div>
  );
}
