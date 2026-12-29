// Issue #60 — small page-level states shared by the ADR-002 kernel-resource
// pages. EntityGrid already renders the grid's loading / error / row states;
// what it can't know is "the operator has no rows at all yet", so the pages
// hand an EmptyState to its `panel` slot (rendered between the header and the
// grid) when the shared list query comes back empty.
//
// Colours come from the theme tokens (text-text, text-text-muted, border-border)
// — never raw hex — so both light and dark themes keep AA contrast.

export function EmptyState({
  title,
  hint,
}: {
  title: string;
  hint?: string;
}) {
  return (
    <div
      role="status"
      className="mb-3 rounded-md border border-border bg-surface-raised px-4 py-3 text-sm"
    >
      <p className="font-medium text-text">{title}</p>
      {hint && <p className="text-text-muted mt-0.5">{hint}</p>}
    </div>
  );
}
