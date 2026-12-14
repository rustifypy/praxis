import { useState } from "react";

import * as deploymentApi from "../deployment";
import type { DeploymentRow } from "../deployment";
import { useDismiss } from "../hooks";
import { Button } from "./Button";
import { ComposeChanges } from "./ComposeChanges";

/**
 * What the running semantic layer owes, as the steps to pay it: edit the file, run it, check.
 * The check is the one the server makes through the running Cube; a warehouse whose old settings
 * still work can pass before the file is run, which the last step says.
 */
export function ApplyChanges({
  source,
  onClose,
  onApplied,
}: {
  source: DeploymentRow;
  onClose: () => void;
  onApplied: () => void;
}) {
  const [checking, setChecking] = useState(false);
  const [left, setLeft] = useState<string[]>([]);
  const [error, setError] = useState("");
  const ref = useDismiss<HTMLDivElement>(!checking, onClose);
  const count = Object.keys(source.pending_apply).length;

  const check = async () => {
    setChecking(true);
    setError("");
    try {
      const row = await deploymentApi.applied();
      onApplied();
      const still = Object.keys(row.pending_apply);
      if (still.length === 0) onClose();
      else setLeft(still);
    } catch (err) {
      setError(String(err instanceof Error ? err.message : err));
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="modal-scrim">
      <div
        className="modal modal-wide"
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label="Apply the changes"
      >
        <h2>Apply {count === 1 ? "the change" : `${count} changes`} to the semantic layer</h2>
        <div className="modal-body">
          <ol className="apply-steps">
            <li>
              <p>
                Open the semantic layer's <code>docker-compose.yml</code>, the file you ran it
                from, and make these changes.
              </p>
              <ComposeChanges source={source} />
            </li>
            <li>
              <p>Beside it, run</p>
              <pre className="deploy-cmd">docker compose up -d</pre>
            </li>
            <li>
              <p>
                Check it. Praxis asks the running Cube to query each changed warehouse; a
                warehouse whose old settings still work can pass before the file is run.
              </p>
            </li>
          </ol>
          {error && <p className="banner bad">{error}</p>}
          {left.length > 0 && (
            <p className="banner warn">
              Not yet: {left.join(", ")} still {left.length === 1 ? "fails" : "fail"} through the
              running Cube. Check the lines and that <code>up -d</code> finished, then check
              again.
            </p>
          )}
        </div>
        <footer>
          <Button onClick={onClose} disabled={checking}>
            Later
          </Button>
          <Button variant="primary" disabled={checking} onClick={() => void check()}>
            {checking ? "Checking…" : "Check it now"}
          </Button>
        </footer>
      </div>
    </div>
  );
}
