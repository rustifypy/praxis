import { useEffect, useState } from "react";

import * as api from "../warehouses";
import * as deploymentApi from "../deployment";
import type { DeploymentRow, Reached, Service } from "../deployment";
import type { JobState } from "../warehouses";
import { Button } from "./Button";
import { WarehouseForm, warehouseName } from "./WarehouseForm";
import { BuildModel } from "./BuildModel";
import { Icon } from "./Icon";

/**
 * First-run setup: a warehouse, one deployment at a time (so a failure names its deployment),
 * then the warehouse's model. The step is read from the row, never local state, so a reload resumes it.
 */
export function Onboarding({
  source,
  job,
  onJob,
  onBuilding,
  onChanged,
}: {
  source: DeploymentRow | null;
  job: JobState | null;
  onJob: (job: JobState) => void;
  /** `onboarded` turns true mid-build, so this keeps the screen up until the build ends. */
  onBuilding: (building: boolean) => void;
  onChanged: () => void;
}) {
  const warehouse = source?.warehouses[0];
  const step = !warehouse ? 1 : !source?.store_url ? 2 : !source.sandbox_url ? 3 : 4;

  return (
    <div className="setup">
      <header className="setup-head">
        <h1>Set up your data</h1>
        <p>
          The portal runs nothing itself. You give it a warehouse, it gives you
          a file per deployment, and you run those wherever you like — this
          machine or a server. Then it needs the addresses back, and it builds
          your data model.
        </p>
      </header>

      <ol className="setup-steps">
        <Step n={1} now={step} title="Your warehouse">
          {warehouse ? (
            <p className="setup-done">
              <strong>{warehouse.label}</strong> · {warehouseName(warehouse.driver)} · key{" "}
              <code>{warehouse.key}</code>
              {" — stored, and the deployment secrets are minted."}
            </p>
          ) : (
            <Credentials onConnected={onChanged} />
          )}
        </Step>

        <Step n={2} now={step} title="The semantic layer">
          {source && warehouse && (
            <Handover
              service="semantic"
              blurb="Cube, the model store that holds your data model, and Cube Store. Everything the agent answers comes through it."
              placeholder="http://localhost:8000"
              stored={source.store_url}
              onSaved={async () => {
                // The file just run declares the warehouse, so a check that passes is what
                // records it as applied. One that fails says why when the tables are read.
                await api.checkWarehouse(warehouse.key).catch(() => {});
                onChanged();
              }}
            />
          )}
        </Step>

        {/* Required here, though only `run_python` needs it: skipped, it never gets set up. */}
        <Step n={3} now={step} title="The sandbox">
          {source && step >= 3 && (
            <Handover
              service="sandbox"
              blurb="Where the agent runs Python: ratios, period deltas, and charts drawn from a script. Its own deployment, sharing no network, volume or secret with the other."
              placeholder="http://localhost:8600"
              stored={source.sandbox_url}
              onSaved={onChanged}
            />
          )}
        </Step>

        <Step n={4} now={step} title="The data model">
          {warehouse && step >= 4 && (
            <>
              <p className="stage-hint">
                One cube per table, with its keys and joins — this is what a question is answered
                from. It reads your schemas first, so choosing tables is instant.
              </p>
              <BuildModel
                warehouse={warehouse.key}
                job={job}
                onJob={onJob}
                onRunning={onBuilding}
              />
            </>
          )}
        </Step>
      </ol>
    </div>
  );
}

function Step({
  n,
  now,
  title,
  children,
}: {
  n: number;
  now: number;
  title: string;
  children?: React.ReactNode;
}) {
  const state = n < now ? "done" : n === now ? "live" : "later";
  return (
    <li className={`setup-step ${state}`}>
      <span className="setup-n">{state === "done" ? <Icon name="check" size={12} /> : n}</span>
      <div className="setup-body">
        <h2>{title}</h2>
        {state === "later" ? (
          <p className="stage-hint">Once the previous step is done.</p>
        ) : (
          children
        )}
      </div>
    </li>
  );
}

function Credentials({ onConnected }: { onConnected: () => void }) {
  return (
    <WarehouseForm
      onConnect={async (body) => {
        await api.addWarehouse(body);
        onConnected();
      }}
      onSave={async () => {}}
    />
  );
}

/** Download, run, paste, check. The address is stored only once it answers, so a wrong one
 *  never makes a half-configured deployment look configured. */
function Handover({
  service,
  blurb,
  placeholder,
  stored,
  onSaved,
}: {
  service: Service;
  blurb: string;
  placeholder: string;
  stored: string;
  onSaved: () => void | Promise<void>;
}) {
  const [url, setUrl] = useState(stored);
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<Reached | null>(null);
  const [error, setError] = useState("");

  useEffect(() => setUrl(stored), [stored]);

  const check = async () => {
    setChecking(true);
    setError("");
    setResult(null);
    try {
      const body = await deploymentApi.deployed(
        service === "semantic" ? { store_url: url.trim() } : { sandbox_url: url.trim() },
      );
      const reached = body.checked[service] ?? null;
      setResult(reached);
      if (reached?.ok) await onSaved();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setChecking(false);
    }
  };

  // The file with the password written in exists only in this page's memory: offered from
  // there while it lasts, and from the server, passwords blank, once it is gone.
  const once = service === "semantic" ? deploymentApi.oneTimeCompose() : "";
  const [blob, setBlob] = useState("");
  useEffect(() => {
    if (!once) return;
    const url = URL.createObjectURL(new Blob([once], { type: "application/yaml" }));
    setBlob(url);
    return () => URL.revokeObjectURL(url);
  }, [once]);

  return (
    <>
      <p className="stage-hint">{blurb}</p>

      <div className="setup-get">
        <a
          className="deploy-download"
          href={blob || deploymentApi.composeUrl(service)}
          download="docker-compose.yml"
        >
          Download docker-compose.yml
        </a>
        <span className="stage-hint">
          {service === "sandbox"
            ? "It holds the token this portal uses to reach the sandbox, and nothing else — not your warehouse password, and nothing that can sign a Cube token. Keep it, since editing it later is how you change its limits."
            : once
              ? "It holds your warehouse password and this deployment's secrets. Praxis keeps no copy of the password, so this is the one download that has it: keep the file private, and keep it — a later warehouse is an edit to it."
              : 'Praxis keeps no warehouse password, so this copy leaves it as "" — fill in every line ending in # fill in before running it. It also holds this deployment\'s secrets: keep it private.'}
        </span>
      </div>

      <p>Save it anywhere, then in that directory — nothing else needs to be there:</p>
      <pre className="deploy-cmd">docker compose up -d</pre>

      <label className="setup-url">
        <span>Its address, as this machine reaches it</span>
        <input
          value={url}
          placeholder={placeholder}
          spellCheck={false}
          onChange={(e) => {
            setUrl(e.target.value);
            setResult(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && url.trim() && !checking) void check();
          }}
        />
        <small>
          A deployment on a server is its hostname, not localhost.
        </small>
      </label>

      <Button
        variant="primary"
        disabled={checking || !url.trim()}
        onClick={() => void check()}
      >
        {checking ? "Checking…" : stored ? "Check again" : "Check and continue"}
      </Button>

      {error && <p className="banner bad">{error}</p>}
      {result && !result.ok && (
        <p className="banner bad">
          {result.detail || "It did not answer."}
        </p>
      )}
      {result?.ok && <p className="banner good">It answered. </p>}
      {result?.warnings.map((warning) => (
        <p className="banner warn" key={warning}>
          {warning}
        </p>
      ))}
    </>
  );
}
