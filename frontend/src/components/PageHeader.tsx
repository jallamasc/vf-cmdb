import type { ReactNode } from "react";

/**
 * The one page header (issue #64).
 *
 * Every page used to set its own `h1` — `text-2xl font-semibold`, `text-xl`,
 * `text-2xl font-bold`, with `mb-1`/`mb-2`/`mb-3`/none — so the pages of the
 * app disagreed about the size of the same element. `PageHeader` owns the one
 * size (`text-2xl font-semibold`) and one spacing scale:
 *
 *   title                          25px semibold, tight leading
 *   subtitle                       14px secondary, 4px below the title
 *   actions                        right-aligned, vertically top-aligned
 *   block                          16px below the whole header (mb-4)
 *
 * Optional `eyebrow` renders above the title for detail pages that sit in a
 * hierarchy (Device Dashboard, Region Detail) where the record type is the
 * context and the record name is the headline.
 */
export default function PageHeader({
  title,
  subtitle,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  eyebrow?: string;
}) {
  return (
    <div className="mb-4 flex items-start justify-between gap-4 flex-wrap">
      <div className="min-w-0">
        {eyebrow && (
          <p className="text-xs font-medium uppercase tracking-wide text-text-secondary mb-1">
            {eyebrow}
          </p>
        )}
        <h1 className="text-2xl font-semibold text-text leading-tight break-words">
          {title}
        </h1>
        {subtitle && (
          <p className="text-sm text-text-secondary mt-1">{subtitle}</p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
    </div>
  );
}
