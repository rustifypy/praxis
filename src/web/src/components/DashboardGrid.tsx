import { ago } from "../hooks";
import type { DashboardRow } from "../types";
import { Button } from "./Button";
import { Empty } from "./Empty";
import { Failure } from "./Failure";
import { PageHeader } from "./PageHeader";

/**
 * Every dashboard as a card, the Boards mode's front page. A dashboard opens over the full width,
 * as an agent does: its tiles need the room more than switching board needs a list beside them.
 */
export function DashboardGrid({
  dashboards,
  error,
  onOpen,
  onCreate,
  onRetry,
}: {
  dashboards: DashboardRow[];
  /** Why the list could not be read, or undefined. */
  error?: string;
  onOpen: (id: string) => void;
  onCreate: () => void;
  onRetry: () => void;
}) {
  return (
    <div className="page">
      <PageHeader
        title="Dashboards"
        meta={dashboards.length === 1 ? "1 dashboard" : `${dashboards.length} dashboards`}
        actions={
          <Button variant="primary" onClick={onCreate}>
            New dashboard
          </Button>
        }
      />
      <div className="page-body">
        {error ? (
          <Failure what="the dashboards" error={error} onRetry={onRetry} />
        ) : dashboards.length === 0 ? (
          <Empty
            title="No dashboards yet"
            action={
              <Button variant="primary" onClick={onCreate}>
                New dashboard
              </Button>
            }
          >
            A dashboard keeps the questions you ask again. Make one, then in chat run a query and
            say “save that to the dashboard”.
          </Empty>
        ) : (
          <ul className="grid-cards">
            {dashboards.map((board) => (
              <li key={board.id}>
                <button className="grid-card" onClick={() => onOpen(board.id)}>
                  <span className="grid-card-head">
                    <span className="grid-card-title">{board.title}</span>
                  </span>
                  <span className="grid-card-desc">
                    {board.tiles === 0
                      ? "No tiles yet — ask in chat to save a query to it."
                      : board.tile_titles.join(" · ")}
                  </span>
                  <span className="grid-card-foot">
                    <span>
                      {board.tiles === 1 ? "1 tile" : `${board.tiles} tiles`}
                      {board.ref && ` · on ${board.ref}`}
                    </span>
                    <span>
                      {board.refreshed_at
                        ? `Refreshed ${ago(board.refreshed_at)}`
                        : "Never refreshed"}
                    </span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
