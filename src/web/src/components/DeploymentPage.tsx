import { useEffect, useState } from "react";

import * as deploymentApi from "../deployment";
import type { DeploymentRow, Reached, Service } from "../deployment";
import { healthOf } from "../deployment";
import { Button } from "./Button";
import { PageHeader } from "./PageHeader";

/**
 * Setup's Deployment: the two services praxis is told about and never runs. Each is its address,
 * checked before it is stored, and its compose file. Moving a service is a new address here; the
 * first-run steps for running one are onboarding's.
 */
export function DeploymentPage({
  source,
  onRefresh,
}: {
  source: DeploymentRow;
  onRefresh: () => void;
}) {
  const health = healthOf(source);
  return (
    <div className="detail setup-page">
      <PageHeader
        title="Deployment"
        lead={<span className={`health-dot ${health.tone}`} title={source.health.status} />}
        meta={health.label}
      />
      <div className="setup-body">
        <ServicePanel
          service="semantic"
          title="Semantic layer"
          blurb="Cube, the model store that holds your data model, and Cube Store. Everything the agent answers comes through it."
          stored={source.store_url}
          problem={source.store_error}
          download='Passwords are left as "" to fill in: praxis keeps none.'
          onSaved={onRefresh}
        />
        <ServicePanel
          service="sandbox"
          title="Sandbox"
          blurb="Where the agent runs Python: ratios, period deltas, and charts drawn from a script. Its own deployment, sharing no network, volume or secret with the other."
          stored={source.sandbox_url}
          problem={source.sandbox_reason}
          download="It holds the token this portal uses to reach the sandbox, and nothing else."
          onSaved={onRefresh}
        />
      </div>
    </div>
  );
}

/** One service: where it is, whether it answered, and its file. */
function ServicePanel({
  service,
  title,
  blurb,
  stored,
  problem,
  download,
  onSaved,
}: {
  service: Service;
  title: string;
  blurb: string;
  stored: string;
  problem: string;
  download: string;
  onSaved: () => void;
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
      if (reached?.ok) onSaved();
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setChecking(false);
    }
  };

  return (
    <section className="setup-service">
      <div className="panel-head">
        <h2>{title}</h2>
        <a
          className="btn btn-default"
          href={deploymentApi.composeUrl(service)}
          download="docker-compose.yml"
          title={download}
        >
          Download compose file
        </a>
      </div>
      <p className="wh-note">{blurb}</p>
      {problem && !result && <p className="banner bad">{problem}</p>}

      <form
        className="service-address"
        onSubmit={(e) => {
          e.preventDefault();
          if (url.trim() && !checking) void check();
        }}
      >
        <label>
          <span>Address, as this machine reaches it</span>
          <input
            value={url}
            spellCheck={false}
            onChange={(e) => {
              setUrl(e.target.value);
              setResult(null);
            }}
          />
        </label>
        <Button type="submit" disabled={checking || !url.trim()}>
          {checking ? "Checking…" : url.trim() === stored ? "Check" : "Check and save"}
        </Button>
      </form>

      {error && <p className="banner bad">{error}</p>}
      {result && !result.ok && <p className="banner bad">{result.detail || "It did not answer."}</p>}
      {result?.ok && <p className="banner good">It answered{url.trim() !== stored ? ", and is saved" : ""}.</p>}
      {result?.warnings.map((warning) => (
        <p className="banner warn" key={warning}>
          {warning}
        </p>
      ))}
    </section>
  );
}
