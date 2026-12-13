import type { DeploymentRow } from "../deployment";
import { servingNote } from "../deployment";
import type { JobState } from "../warehouses";
import { ModelEditor } from "./ModelEditor";

/**
 * Setup's Model: the editor, given the whole screen. Every warehouse's files are one model on a
 * ref, so the tree shows them all, each warehouse's under its folder. The editor draws the page's
 * header, because the ref it is on, Validate and Deploy are its state.
 */
export function ModelPage({
  source,
  job,
  onRefresh,
}: {
  source: DeploymentRow;
  job: JobState | null;
  onRefresh: () => void;
}) {
  return (
    <div className="detail setup-page">
      <ModelEditor
        meta={servingNote(source)}
        deployed={source.deployed}
        warehouses={source.warehouses.map((w) => w.key)}
        settled={job?.done ? (job.id ?? "") : ""}
        onChanged={onRefresh}
      />
    </div>
  );
}
