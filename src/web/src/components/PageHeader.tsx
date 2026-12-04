import type { ReactNode } from "react";

/**
 * The top of every page: what it is on the left, what you can do on the right.
 *
 * `meta` is one line of facts under the title (counts, when, where), `status` sits beside the
 * title, and `children` is whatever belongs to the header but not to that line: a description,
 * a tab switch. One primary action at most, and it goes last in `actions`.
 */
export function PageHeader({
  title,
  status,
  meta,
  actions,
  lead,
  children,
}: {
  title: ReactNode;
  status?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  /** Before the title, such as a health dot. */
  lead?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div className="page-head-row">
        <div className="page-head-titles">
          <div className="page-head-title">
            {lead}
            <h1>{title}</h1>
            {status}
          </div>
          {meta && <div className="page-head-meta">{meta}</div>}
        </div>
        {actions && <div className="page-head-actions">{actions}</div>}
      </div>
      {children}
    </header>
  );
}
