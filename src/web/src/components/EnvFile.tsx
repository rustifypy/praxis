import { envText, type EnvName } from "../deployment";
import { Copy } from "./Copy";

/**
 * The `.env` beside the semantic hand-over: the warehouse secrets that file names and does not
 * hold. Shown whole, like the compose file, so it can replace what is there. A value typed on
 * this page is shown in full; any other is a name, since the portal never kept its value.
 */
export function EnvFile({ names }: { names: EnvName[] }) {
  if (!names.length) return null;
  const { text, blank } = envText(names);
  return (
    <div className="env-file">
      <p>
        Beside it, a file named <code>.env</code> holding your warehouse{" "}
        {names.length === 1 ? "secret" : "secrets"}. Praxis does not keep{" "}
        {names.length === 1 ? "it" : "them"}, and the file above only names{" "}
        {names.length === 1 ? "it" : "them"}:
      </p>
      <div className="env-file-body">
        <pre className="deploy-cmd">{text}</pre>
        <Copy value={text} />
      </div>
      {blank > 0 && (
        <p className="stage-hint">
          A line ending in <code>=</code> was typed before this page was opened, so only your{" "}
          <code>.env</code> has it — keep the value already there. For a new one, edit the
          warehouse and type it again.
        </p>
      )}
    </div>
  );
}
