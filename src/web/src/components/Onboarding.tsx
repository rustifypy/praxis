import { useCallback, useEffect, useState } from "react";

import * as api from "../warehouses";
import * as assistantApi from "../assistant";
import * as deploymentApi from "../deployment";
import type { Assistant, Setup, SetupStep } from "../assistant";
import type { DeploymentRow, Reached, Service } from "../deployment";
import type { JobState } from "../warehouses";
import { Button } from "./Button";
import { WarehouseForm, warehouseName } from "./WarehouseForm";
import { BuildModel } from "./BuildModel";
import { Icon } from "./Icon";
import { Effort, ProviderForm } from "./ProviderForm";

/**
 * First-run setup, one step per screen: the language model, a warehouse, one deployment at a time
 * (so a failure names its deployment), then the warehouse's model. Which steps are done comes from
 * the server (`GET /setup`) and the live one is the first that is not, so a reload resumes it. A
 * finished step can be reopened to look at or change; a later one cannot be skipped to.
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
  const [setup, setSetup] = useState<Setup | null>(null);
  const [assistant, setAssistant] = useState<Assistant | null>(null);
  const [error, setError] = useState("");
  // A finished step someone reopened; null follows the live one.
  const [open, setOpen] = useState<SetupStep["id"] | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [steps, model] = await Promise.all([assistantApi.setup(), assistantApi.assistant()]);
      setSetup(steps);
      setAssistant(model);
      setError("");
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  }, []);

  // Again whenever the row moves: a stored address or a built model is a step done.
  useEffect(() => {
    void refresh();
  }, [refresh, source]);

  /** A step finished: back to following the live one, and tell the app. */
  const advance = () => {
    setOpen(null);
    onChanged();
    void refresh();
  };

  if (!setup || !assistant) {
    return (
      <div className="setup">
        {error && <p className="banner bad wiz-wide">{error}</p>}
      </div>
    );
  }

  const live = setup.steps.find((step) => !step.done)?.id ?? "data_model";
  const shown = open ?? live;
  const index = setup.steps.findIndex((step) => step.id === shown);
  const warehouse = source?.warehouses[0];
  const summary: Record<SetupStep["id"], string> = {
    model: assistant.preferences.query_model,
    warehouse: warehouse ? `${warehouse.label} · ${warehouseName(warehouse.driver)}` : "",
    semantic: source?.store_url ?? "",
    sandbox: source?.sandbox_url ?? "",
    data_model: "cubes built",
  };

  return (
    <div className="setup">
      <header className="setup-head wiz-wide">
        <h1>Set up your data</h1>
        <p>
          A model to answer with, a warehouse to read, two deployments you run wherever you like,
          and a data model built from your tables. Each step is saved as you finish it, so you can
          close this and come back.
        </p>
      </header>

      <nav className="wiz-wide" aria-label="Setup steps">
        <ol className="wiz-steps">
          {setup.steps.map((step, n) => {
            const reachable = step.done || step.id === live;
            const state = step.id === shown ? "live" : step.done ? "done" : "later";
            return (
              <li key={step.id}>
                <button
                  type="button"
                  className={`wiz-step ${state}`}
                  disabled={!reachable}
                  aria-current={step.id === shown ? "step" : undefined}
                  onClick={() => setOpen(step.id === live ? null : step.id)}
                >
                  <span className="wiz-step-title">
                    <span className="wiz-n">
                      {step.done ? <Icon name="check" size={11} /> : n + 1}
                    </span>
                    {step.title}
                  </span>
                  <span className="wiz-step-sub">
                    {step.done
                      ? summary[step.id]
                      : step.id === live
                        ? "now"
                        : `after step ${n}`}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      <section className="wiz-panel wiz-wide">
        <div className="wiz-kicker">
          Step {index + 1} of {setup.steps.length}
        </div>

        {shown === "model" && (
          <>
            <h2>The language model</h2>
            <p className="form-hint">
              What answers questions, writes queries and describes your tables. It comes first
              because the data model is built with it — and a wrong key is cheaper to find before
              you start two deployments.
            </p>
            <ProviderForm
              assistant={assistant}
              picker="tiles"
              onChange={(next) => {
                setAssistant(next);
                // Stay to read the answer: Continue moves on, rather than the step vanishing.
                if (next.answering) {
                  setOpen("model");
                  void refresh();
                }
              }}
            />
            <Advanced assistant={assistant} onChange={setAssistant} />
            {assistant.answering && live !== "model" && (
              <div className="form-actions">
                <Button variant="primary" onClick={advance}>
                  Continue →
                </Button>
              </div>
            )}
          </>
        )}

        {shown === "warehouse" && (
          <>
            <h2>Your warehouse</h2>
            {warehouse ? (
              <p className="setup-done">
                <strong>{warehouse.label}</strong> · {warehouseName(warehouse.driver)} · key{" "}
                <code>{warehouse.key}</code>
                {" — stored, and the deployment secrets are minted."}
              </p>
            ) : (
              <Credentials onConnected={advance} />
            )}
          </>
        )}

        {shown === "semantic" && source && warehouse && (
          <>
            <h2>The semantic layer</h2>
            <Handover
              service="semantic"
              blurb="Cube, the model store that holds your data model, and Cube Store. Everything the agent answers comes through it."
              placeholder="http://localhost:8000"
              stored={source.store_url}
              onSaved={async () => {
                // The file just run declares the warehouse, so a check that passes is what
                // records it as applied. One that fails says why when the tables are read.
                await api.checkWarehouse(warehouse.key).catch(() => {});
                advance();
              }}
            />
          </>
        )}

        {/* Required here, though only `run_python` needs it: skipped, it never gets set up. */}
        {shown === "sandbox" && source && (
          <>
            <h2>The sandbox</h2>
            <Handover
              service="sandbox"
              blurb="Where the agent runs Python: ratios, period deltas, and charts drawn from a script. Its own deployment, sharing no network, volume or secret with the other."
              placeholder="http://localhost:8600"
              stored={source.sandbox_url}
              onSaved={advance}
            />
          </>
        )}

        {shown === "data_model" && warehouse && (
          <>
            <h2>The data model</h2>
            <p className="form-hint">
              One cube per table, with its keys and joins — what every question is answered from,
              built with the model from step 1. It reads your schemas first, so choosing tables
              is instant.
            </p>
            <BuildModel
              warehouse={warehouse.key}
              job={job}
              onJob={onJob}
              onRunning={onBuilding}
            />
          </>
        )}
      </section>
    </div>
  );
}

/** The two choices besides the provider that are worth making up front: a cheaper model for
 *  the build, which makes one call per table, and how hard the model reasons. */
function Advanced({
  assistant,
  onChange,
}: {
  assistant: Assistant;
  onChange: (next: Assistant) => void;
}) {
  const [modelgen, setModelgen] = useState(assistant.preferences.modelgen_model);
  const [error, setError] = useState("");

  const save = async (values: Parameters<typeof assistantApi.change>[0]) => {
    try {
      onChange(await assistantApi.change(values));
      setError("");
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    }
  };

  return (
    <details className="wiz-advanced">
      <summary>
        Advanced <span className="form-hint">— a cheaper model for the build, and reasoning</span>
      </summary>
      <div className="form-grid">
        <label className="form-field">
          <span>
            Model for building the data model <em>optional</em>
          </span>
          <input
            className="field mono"
            value={modelgen}
            placeholder={assistant.preferences.query_model || "Same as above"}
            disabled={!!assistant.locked.modelgen_model}
            spellCheck={false}
            onChange={(e) => setModelgen(e.target.value)}
            onBlur={() => {
              if (modelgen.trim() !== assistant.preferences.modelgen_model)
                void save({ modelgen_model: modelgen.trim() || null });
            }}
          />
          <small>
            One structured call per table, so a cheaper model adds up. Written{" "}
            <code>provider:model</code>; empty uses the model above.
          </small>
        </label>
        <Effort assistant={assistant} onPick={(effort) => void save({ reasoning_effort: effort })} />
      </div>
      {error && <p className="banner bad">{error}</p>}
    </details>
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
      <p className="form-hint">{blurb}</p>

      <div className="setup-get">
        <a
          className="deploy-download"
          href={blob || deploymentApi.composeUrl(service)}
          download="docker-compose.yml"
        >
          Download docker-compose.yml
        </a>
        <span className="form-hint">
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
          className="field mono"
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
