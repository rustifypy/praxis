import type { ReactNode } from "react";

/**
 * The small heading over a group of things on a page or in a panel: "Reads", "Writes", "Brief".
 * There were four styles of it; this is the one. `count` and `action` sit on the same line.
 */
export function SectionLabel({
  children,
  count,
  action,
  as: Tag = "h4",
}: {
  children: ReactNode;
  count?: number;
  action?: ReactNode;
  as?: "h3" | "h4" | "h5" | "span";
}) {
  return (
    <div className="section-label">
      <Tag>{children}</Tag>
      {count !== undefined && <span className="section-label-count">{count}</span>}
      {action && <span className="section-label-action">{action}</span>}
    </div>
  );
}
