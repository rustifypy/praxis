import { useEffect, useState } from "react";

import { ago } from "../hooks";
import * as deploymentApi from "../deployment";
import type { DeploymentRow } from "../deployment";
import { healthOf, servingNote } from "../deployment";
import * as refsApi from "../refs";
import type { Refs } from "../refs";
import * as api from "../warehouses";
import type { JobState, RemovalPlan, WarehouseRow } from "../warehouses";
import { Button } from "./Button";
import { BuildModel } from "./BuildModel";
import { Confirm } from "./Confirm";
import { ComposeChanges } from "./ComposeChanges";
import { Info } from "./Info";
import { Menu } from "./Menu";
import { ModelEditor } from "./ModelEditor";
import { PageHeader } from "./PageHeader";
import type { State } from "./Status";
import { StatusBadge } from "./Status";
import { SystemBanners } from "./SystemBanners";
import { warehouseName } from "./WarehouseForm";

/** One word for where a warehouse stands, asked by its card and its detail alike. */
function warehouseState(warehouse: WarehouseRow, pending: boolean): State {
  if (warehouse.removing) return { word: "Removal incomplete", tone: "bad" };
  if (pending) return { word: "Not applied", tone: "warn" };
  if (warehouse.last_check.status === "failed") return { word: "Unreachable", tone: "bad" };
  if (warehouse.last_check.status === "running") return { word: "Testing", tone: "accent" };
  if (!warehouse.modelled) return { word: "Not modelled", tone: "default" };
  return { word: "Ready", tone: "ok" };
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** The data page: every warehouse, what the running deployment owes, and the model. */
export function DataPage({
  source,
  job,
  onJob,
  onRefresh,
  onAdd,
  onEdit,
}: {
  source: DeploymentRow;
  job: JobState | null;
  onJob: (job: JobState) => void;
  onRefresh: () => void;
  onAdd: () => void;
  onEdit: (key: string) => void;
}) {
  const [open, setOpen] = useState(source.warehouses[0]?.key ?? "");
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");

  const health = healthOf(source);
  const busy = Boolean(job && !job.done);
  const pending = Object.entries(source.pending_apply);
  const warehouse = source.warehouses.find((w) => w.key === open) ?? source.warehouses[0];

  // A removed warehouse's card goes; whatever was open falls back to the first.
  useEffect(() => {
    if (open && !source.warehouses.some((w) => w.key === open)) {
      setOpen(source.warehouses[0]?.key ?? "");
    }
  }, [open, source.warehouses]);

  const applied = async () => {
    setApplying(true);
    setError("");
    try {
      await deploymentApi.applied();
      onRefresh();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setApplying(false);
    }
  };

  return (
    <div className="detail">
      <PageHeader
        title="Data"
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

      {/* Only the notices and cards scroll: the editor needs a fixed height for CodeMirror. */}
      <div className="detail-scroll">
        <SystemBanners source={source} />
        {error && <p className="banner bad">{error}</p>}

        {pending.length > 0 && (
          <div className="banner warn apply-banner">
            <p>
              The running deployment was started before{" "}
              {pending
                .map(([key, entry]) => `${key} was ${entry.removed ? "removed" : "changed"}`)
                .join(", ")}
              . Make these changes in the semantic layer's <code>docker-compose.yml</code>, then
              run <code>docker compose up -d</code> beside it. A warehouse whose old settings
              still work may test as reachable before then.
            </p>
            <ComposeChanges source={source} />
            <div className="apply-actions">
              <Button variant="primary" disabled={applying} onClick={() => void applied()}>
                {applying ? "Checking…" : "I've applied it"}
              </Button>
            </div>
          </div>
        )}

        {health.tone === "bad" && (
          <p className="banner bad">The semantic layer is answering, but: {health.label}.</p>
        )}
        {source.store_error && (
          <p className="banner bad">
            The model store at <code>{source.store_url || "(none configured)"}</code> is not
            answering, so nothing below can say what the model holds: {source.store_error}
          </p>
        )}

        <ul className="grid-cards warehouse-cards">
          {source.warehouses.map((w) => (
            <li key={w.key}>
              <button
                className={`grid-card ${w.key === warehouse?.key ? "on" : ""}`}
                aria-pressed={w.key === warehouse?.key}
                onClick={() => setOpen(w.key)}
              >
                <span className="grid-card-head">
                  <span className="grid-card-title">{w.label}</span>
                  <StatusBadge quiet state={warehouseState(w, Boolean(source.pending_apply[w.key]))} />
                </span>
                <span className="grid-card-desc">{w.description || warehouseName(w.driver)}</span>
                <span className="grid-card-foot">
                  <span>
                    {plural(w.cubes.length, "cube")}, {plural(w.views.length, "view")}
                  </span>
                  <code>{w.key}</code>
                </span>
              </button>
            </li>
          ))}
        </ul>

        {warehouse && (
          <WarehouseDetail
            key={warehouse.key}
            warehouse={warehouse}
            pending={Boolean(source.pending_apply[warehouse.key])}
            defaultRef={source.default_ref}
            job={job}
            onJob={onJob}
            onRefresh={onRefresh}
            onEdit={() => onEdit(warehouse.key)}
          />
        )}
      </div>

      <ModelEditor
        deployed={source.deployed}
        warehouse={warehouse?.key ?? ""}
        settled={job?.done ? (job.id ?? "") : ""}
        onChanged={onRefresh}
      />
    </div>
  );
}

/** One warehouse: test it, edit it, build or rebuild it on a ref, or remove it from every ref. */
function WarehouseDetail({
  warehouse,
  pending,
  defaultRef,
  job,
  onJob,
  onRefresh,
  onEdit,
}: {
  warehouse: WarehouseRow;
  pending: boolean;
  defaultRef: string;
  job: JobState | null;
  onJob: (job: JobState) => void;
  onRefresh: () => void;
  onEdit: () => void;
}) {
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState("");
  const [rebuilding, setRebuilding] = useState(false);
  const [confirmRebuild, setConfirmRebuild] = useState(false);
  const [refs, setRefs] = useState<Refs | null>(null);
  const [target, setTarget] = useState("");
  const [plan, setPlan] = useState<RemovalPlan | null>(null);

  const busy = Boolean(job && !job.done);
  const mine = Boolean(job && job.key === warehouse.key);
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
      try {
        await api.checkWarehouse(warehouse.key);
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
    <section className="detail-panel">
      <div className="panel-head">
        <h3>{warehouse.label}</h3>
        <StatusBadge quiet state={warehouseState(warehouse, pending)} />
        <span className="panel-meta">
          {warehouseName(warehouse.driver)} · key <code>{warehouse.key}</code>
          {warehouse.refs.length > 0 && ` · on ${warehouse.refs.join(", ")}`}
          {check.finished_at && ` · tested ${ago(check.finished_at)}`}
        </span>
        <span className="panel-actions">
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
        </span>
      </div>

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

      {(rebuilding || (busy && mine)) && (
        <div className="rebuild">
          <div className="panel-head">
            <h4>{warehouse.modelled ? "Rebuild" : "Build"}</h4>
            <Info label={warehouse.modelled ? "About rebuilding" : "About building"}>
              Every stage from scratch: read the warehouse, emit one cube per table, then
              descriptions and views if you ask for them. It is saved to the ref you choose as one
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
            This warehouse's files on the ref you pick are rewritten in one save, from the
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
