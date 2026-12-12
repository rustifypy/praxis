import type { DeploymentRow } from "../deployment";
import { servingNote } from "../deployment";
import type { JobState } from "../warehouses";
import { ModelEditor } from "./ModelEditor";
import { PageHeader } from "./PageHeader";

/**
 * Setup's Model: the editor, given the whole screen. Every warehouse's files are one model on a
 * ref, so the tree shows them all; arriving from a warehouse narrows it to that one's.
 */
export function ModelPage({
  source,
  job,
  only,
  onOnly,
  onRefresh,
}: {
  source: DeploymentRow;
  job: JobState | null;
  only: string;
  onOnly: (key: string) => void;
  onRefresh: () => void;
}) {
  const known = source.warehouses.some((w) => w.key === only) ? only : "";
  return (
    <div className="detail setup-page">
      <PageHeader
        title="Model"
        meta={servingNote(source)}
        actions={
          source.warehouses.length > 1 && (
            <label className="ref-choice">
              Show
              <select
                className="dash-select"
                value={known}
                onChange={(e) => onOnly(e.target.value)}
              >
                <option value="">every warehouse</option>
                {source.warehouses.map((w) => (
                  <option key={w.key} value={w.key}>
                    {w.label}
                  </option>
                ))}
              </select>
            </label>
          )
        }
      />
      <ModelEditor
        deployed={source.deployed}
        warehouse={known || source.warehouses[0]?.key || ""}
        only={known}
        settled={job?.done ? (job.id ?? "") : ""}
        onChanged={onRefresh}
      />
    </div>
  );
}
