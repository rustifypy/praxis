import { Button } from "./Button";
import { Icon } from "./Icon";

/**
 * Something did not load. Says what, gives the server's own reason, and offers to try again:
 * the reason is usually a service that was down for a moment, and reloading the whole app to
 * ask again lost whatever else was open.
 */
export function Failure({
  what,
  error,
  onRetry,
}: {
  /** What could not be loaded, as the end of "Could not load …". */
  what: string;
  error: string;
  onRetry?: () => void;
}) {
  return (
    <div className="failure" role="alert">
      <Icon name="alert" size={16} />
      <div className="failure-body">
        <h3>Could not load {what}</h3>
        <p>{error.replace(/^Error:\s*/, "")}</p>
        {onRetry && (
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        )}
      </div>
    </div>
  );
}
