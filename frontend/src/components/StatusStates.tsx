import type { ReactNode } from "react";
import { useState } from "react";

/**
 * Shared async-state primitives (issue #64).
 *
 * One implementation of loading / error / empty for every page, built from the
 * design tokens (`tokens.css` + `index.css` skeleton variants) so pages stop
 * re-implementing shimmer with `animate-pulse` and inline styles.
 *
 * All three are announced politely to assistive technology:
 * - `LoadError` is a `role="alert"` region (assertive — the user is blocked).
 * - `TableSkeleton` / `CardSkeleton` are `role="status"` with the real
 *   description in an sr-only span and purely decorative `aria-hidden` bars.
 * - `EmptyState` is plain content — the emptiness is the message itself.
 */

/**
 * Loading placeholder shaped like a data table: an optional header band plus
 * `rows` × `columns` shimmering bars whose widths vary so the block reads as
 * content, not a solid box. `label` is what is loading, announced to screen
 * readers; the visible bars are decorative.
 *
 * Shimmer comes from `.vf-skeleton-line` (index.css) and automatically stops
 * under `prefers-reduced-motion: reduce` via the global reduced-motion rule.
 */
export function TableSkeleton({
  label,
  rows = 6,
  columns = 4,
}: {
  label: string;
  /** Placeholder body rows to draw (previously-loaded row count when known). */
  rows?: number;
  /** Placeholder columns per row. */
  columns?: number;
}) {
  // A few believable column widths (percent) so rows don't look identical.
  const COL_WIDTHS = [22, 16, 28, 12, 34, 18];
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className="vf-skeleton-table"
    >
      <span className="sr-only">{label}</span>
      <div aria-hidden="true" className="flex gap-3 mb-3">
        {Array.from({ length: columns }).map((_, i) => (
          <span
            key={`h-${i}`}
            className="vf-skeleton-line vf-skeleton-line-header flex-1"
          />
        ))}
      </div>
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={`r-${i}`}
          aria-hidden="true"
          className="flex gap-3 py-2 border-t border-border"
        >
          {Array.from({ length: columns }).map((_, j) => (
            <span
              key={`c-${j}`}
              className={`vf-skeleton-line flex-1 ${
                COL_WIDTHS[(i + j) % COL_WIDTHS.length] < 20 ? "w-16" : ""
              }`}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

/**
 * Loading placeholder shaped like a content card: a title bar plus `lines`
 * body bars of staggered width.
 */
export function CardSkeleton({
  label,
  lines = 3,
}: {
  label: string;
  lines?: number;
}) {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="vf-skeleton-card">
      <span className="sr-only">{label}</span>
      <div aria-hidden="true" className="space-y-2.5">
        <span className="vf-skeleton-line vf-skeleton-line-title" />
        {Array.from({ length: lines }).map((_, i) => (
          <span
            key={i}
            className={`vf-skeleton-line ${i % 2 === 0 ? "w-4/5" : "w-3/5"}`}
          />
        ))}
      </div>
    </div>
  );
}

/**
 * A load failure that always offers a way forward: what failed, why (when
 * known), and a "Try again" button that disables itself while the retry
 * promise is in flight so a double-click can't stack requests.
 *
 * `onRetry` may return a promise (React Query's `refetch`,
 * `invalidateQueries`); the busy state releases when it settles.
 */
export function LoadError({
  what,
  message,
  onRetry,
}: {
  /** What failed to load, e.g. "network devices" — rendered as "Couldn't load X". */
  what: string;
  /** The underlying reason, if the caller has one. */
  message?: string;
  /** Retry callback; may return a promise. */
  onRetry: () => unknown;
}) {
  const [retrying, setRetrying] = useState(false);
  const handleRetry = () => {
    if (retrying) return;
    setRetrying(true);
    Promise.resolve(onRetry())
      .catch(() => {
        /* the error state itself stays visible; no extra handling here */
      })
      .finally(() => setRetrying(false));
  };
  return (
    <div
      role="alert"
      className="rounded-md border border-error bg-error-subtle px-4 py-3 text-text"
    >
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-2.5 w-2.5 rounded-full bg-error"
        />
        <p className="text-sm font-semibold">Couldn&apos;t load {what}</p>
      </div>
      <p className="mt-1 text-sm text-text-secondary">
        {message ?? "The backend didn't respond. Check your connection and try again."}
      </p>
      <button
        type="button"
        onClick={handleRetry}
        disabled={retrying}
        className="mt-3 rounded-md px-3 py-1.5 text-sm font-medium bg-error-strong text-white hover:bg-error-strong-hover disabled:opacity-50 disabled:cursor-not-allowed"
      >
        Try again
      </button>
    </div>
  );
}

/**
 * The one empty-state surface: a title, an optional one-line explanation and
 * an optional action (usually a link to where the record gets created).
 */
export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="vf-empty-state border border-dashed border-border rounded-lg">
      <p className="text-sm font-medium">{title}</p>
      {description && (
        <p className="text-xs mt-1 max-w-md">{description}</p>
      )}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}
