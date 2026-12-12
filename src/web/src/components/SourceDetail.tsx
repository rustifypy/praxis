import { useState } from "react";

import { ago } from "../hooks";
import * as api from "../sources";
import type { DeploymentRow, JobState, WarehouseRow } from "../sources";
import { healthOf, servingNote } from "../sources";
import { Button } from "./Button";
import { warehouseName } from "./AddSource";
import { BuildModel } from "./BuildModel";
import { Confirm } from "./Confirm";
import { Info } from "./Info";
import { Menu } from "./Menu";
import { ModelEditor } from "./ModelEditor";
import { PageHeader } from "./PageHeader";
import { SystemBanners } from "./SystemBanners";

/** The data page: the warehouse, the deployment it is served from, and its model. */
export function SourceDetail({
  source,
  warehouse,
  job,
  onJob,
  onRefresh,
  onEdit,
}: {
  source: DeploymentRow;
  warehouse: WarehouseRow;
  job: JobState | null;
  onJob: (job: JobState) => void;
  onRefresh: () => void;
  onEdit: () => void;
}) {
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const [rebuilding, setRebuilding] = useState(false);
  const [confirmRebuild, setConfirmRebuild] = useState(false);

  const health = healthOf(source);
  const busy = Boolean(job && !job.done);
  const pending = source.pending_apply[warehouse.key];
  const check = warehouse.last_check;
  const checkedAt = check.finished_at ?? 0;

  const test = async () => {
    setChecking(true);
    setError("");
    try {
      await api.probe();
      await api.checkWarehouse(warehouse.key);
      onRefresh();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="detail">
      <PageHeader
        title={warehouse.label}
        lead={<span className={`health-dot ${health.tone}`} title={source.health.status} />}
        meta={
          <>
            {warehouseName(warehouse.driver)}
            {" · key "}
            <code>{warehouse.key}</code>
            {` · ${servingNote(source)}`}
            {checkedAt > 0 && ` · checked ${ago(checkedAt)}`}
          </>
        }
        actions={
          <>
            <Button disabled={checking} onClick={() => void test()}>
              {checking ? "Testing…" : "Test connection"}
            </Button>
            {/* No link to Cube: its port is not published, only the store's. */}
            <Menu
              label="Warehouse actions"
              items={[
                {
                  label: "Edit the warehouse",
                  onSelect: onEdit,
                  disabled: busy ? "a job is running" : undefined,
                },
                {
                  label: "Rebuild its model",
                  onSelect: () => setConfirmRebuild(true),
                  disabled: busy ? "a job is running" : undefined,
                },
              ]}
            />
          </>
        }
      >
        {warehouse.description && <p>{warehouse.description}</p>}
      </PageHeader>

      {/* Only the warehouse's notices scroll: the editor needs a fixed height for CodeMirror. */}
      <div className="detail-scroll">
      <SystemBanners source={source} />

      {error && <p className="banner bad">{error}</p>}
      {pending && (
        <div className="banner warn">
          <p>
            {warehouse.label} has changed since the running deployment was last checked against
            it, so Cube may still have its old settings. Download the semantic layer's file again
            and run <code>docker compose up -d</code> beside it, then test the connection.
          </p>
          <a className="deploy-download" href={api.composeUrl("semantic")} download>
            Download docker-compose.yml
          </a>
        </div>
      )}
      {!pending && check.status === "failed" && (
        <p className="banner bad">The last test could not query {warehouse.label}: {check.detail}</p>
      )}
      {health.tone === "bad" && (
        <p className="banner bad">
          Cube is answering but the database is not reachable from it: {health.label}. The
          credentials are in the deployment's own compose file, so fixing them means{" "}
          <Button variant="link" onClick={onEdit}>
            editing the warehouse
          </Button>{" "}
          here and re-running that file — a container's environment cannot be changed in place.
        </p>
      )}
      {source.store_error && (
        <p className="banner bad">
          The model store at <code>{source.store_url || "(none configured)"}</code> is not
          answering, so nothing below can say what the model holds: {source.store_error}
        </p>
      )}

      {(rebuilding || busy) && (
        <section className="detail-panel">
          <div className="panel-head">
            <h3>Rebuild</h3>
            <Info label="About rebuilding">
              Every stage from scratch: read the warehouse, emit one cube per table, then
              descriptions and views if you ask for them. It is saved to the default ref as one
              new revision, replacing this warehouse's files there and nothing else. There is no
              history to restore from, so hand edits you want to keep belong on another ref.
            </Info>
            {!busy && (
              <Button variant="link" onClick={() => setRebuilding(false)}>
                Cancel
              </Button>
            )}
          </div>
          <BuildModel warehouse={warehouse.key} job={job} rebuilding onJob={onJob} />
        </section>
      )}

      </div>

      <ModelEditor deployed={source.deployed} warehouse={warehouse.key} onChanged={onRefresh} />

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
            This warehouse's files on the default ref are rewritten in one save, from the warehouse
            as it is now; no other warehouse's files are touched. Its views and descriptions are
            regenerated, so anything hand-written there is replaced, and there is no history to
            bring it back from.
          </p>
          <p>
            Nothing stops serving in the meantime: the new model is compiled on a throwaway ref
            first and only saved if Cube accepts it. To keep the current model, make a new ref
            from it before rebuilding.
          </p>
        </Confirm>
      )}
    </div>
  );
}
