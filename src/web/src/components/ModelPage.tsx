import type { DeploymentRow } from "../deployment";
import { servingNote } from "../deployment";
import type { JobState } from "../warehouses";
import { ModelEditor } from "./ModelEditor";
import { PageHeader } from "./PageHeader";

/**
 * Setup's Model: the editor, given the whole screen. Every warehouse's files are one model on a
 * ref, so the tree shows them all, each warehouse's under its folder.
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
      <PageHeader title="Model" meta={servingNote(source)} />
      <ModelEditor
        deployed={source.deployed}
        warehouses={source.warehouses.map((w) => w.key)}
        settled={job?.done ? (job.id ?? "") : ""}
        onChanged={onRefresh}
      />
    </div>
  );
}
