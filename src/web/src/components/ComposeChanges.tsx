import { handoverOf, type DeploymentRow } from "../deployment";
import { Copy } from "./Copy";

/** Lines to paste, with Copy beside them. */
function Lines({ lines }: { lines: string[] }) {
  const text = lines.join("\n");
  return (
    <div className="compose-lines">
      <pre className="deploy-cmd">{text}</pre>
      <Copy value={text} />
    </div>
  );
}

/**
 * The edits a pending warehouse needs in the semantic compose file already running. The portal
 * keeps no password, so it cannot hand over a new file: what changed is written out here, with
 * a password just typed written in. After a reload only the server's copy is left, and its
 * passwords are `""  # fill in`.
 */
export function ComposeChanges({ source }: { source: DeploymentRow }) {
  const pending = Object.entries(source.pending_apply);
  const counted = pending.some(([key, entry]) => entry.removed || handoverOf(key)?.datasources);
  return (
    <div className="compose-changes">
      {pending.map(([key, entry]) => {
        const prefix = `CUBEJS_DS_${key.toUpperCase()}_`;
        if (entry.removed) {
          return (
            <p key={key}>
              <strong>{key}</strong>: delete every line starting <code>{prefix}</code>.
            </p>
          );
        }
        const given = handoverOf(key);
        if (!given) {
          return (
            <div key={key}>
              <p>
                <strong>{key}</strong>: its lines in <code>x-cube-env</code> should read as below. A
                line ending in <code># fill in</code> is a password praxis does not keep: type it in,
                or keep the value your file already has.
              </p>
              <Lines lines={source.compose_lines[key] ?? []} />
            </div>
          );
        }
        return (
          <div key={key}>
            <p>
              <strong>{key}</strong>:{" "}
              {given.datasources
                ? "add these lines to x-cube-env:"
                : given.replace
                  ? `replace every line starting ${prefix} with these:`
                  : "change these lines to read:"}
            </p>
            <Lines lines={given.lines} />
          </div>
        );
      })}
      {(counted || pending.some(([key]) => !handoverOf(key))) && (
        <div>
          <p>
            And <code>CUBEJS_DATASOURCES</code> should read:
          </p>
          <Lines lines={[source.compose_datasources]} />
        </div>
      )}
    </div>
  );
}
