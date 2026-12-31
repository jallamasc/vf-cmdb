import { useLookups, lookupLabel } from "../lib/columns";

/**
 * Issue #33 — the reusable site scoping select, shared by every listing
 * page. Bound to `GET /api/v1/sites` via the shared `sites` lookup cache;
 * the value is the selected site id, or "" for "All sites".
 */
export default function SiteFilter({
  value,
  onChange,
}: {
  value: number | "";
  onChange: (value: number | "") => void;
}) {
  const { map, isLoading } = useLookups(["sites"]);
  const sites = map["sites"] ?? [];
  return (
    <label className="text-sm text-neutral-600 flex items-center gap-1.5">
      Site:
      <select
        aria-label="Filter by site"
        value={value}
        disabled={isLoading}
        onChange={(e) =>
          onChange(e.target.value === "" ? "" : Number(e.target.value))
        }
        className="border border-neutral-300 rounded px-2 py-1 text-sm"
      >
        <option value="">All sites</option>
        {sites.map((s) => (
          <option key={s.id} value={s.id}>
            {lookupLabel(s)}
          </option>
        ))}
      </select>
    </label>
  );
}
