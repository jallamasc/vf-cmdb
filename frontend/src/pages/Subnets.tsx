import { useState, useCallback } from "react";
import { useQuery, useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import type { ColDef, ICellRendererParams } from "ag-grid-community";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import { api } from "../api";
import { textCol, roCol, numCol, fkCol, selectCol } from "../lib/columns";

/**
 * Phase 5 Task 4 — Subnets used to be a hand-written, entirely read-only pair
 * of tables (no add/edit/delete). It now uses the same `EntityGrid` CRUD
 * pattern as every other section; the backend already supported full CRUD
 * for `subnets-ipv4`/`subnets-ipv6`, only the frontend was a dead end. The
 * two custom, per-row behaviors that don't fit a plain column (live
 * utilization and "next free IP") survive as AG-Grid cell renderers instead
 * of being dropped.
 */

// ---------------------------------------------------------------------------
// Async-state primitives (loading / error) — Issue #28 part B.
// ---------------------------------------------------------------------------

/** Shimmering placeholder rows announced politely to screen readers. */
function TableSkeleton({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-md border p-4 space-y-2.5"
      style={{ borderColor: "var(--color-border)", background: "var(--color-surface)" }}
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: 6 }).map((_, i) => (
        <div
          key={i}
          className="h-4 rounded animate-pulse"
          aria-hidden="true"
          style={{
            width: `${94 - (i % 4) * 14}%`,
            background: "var(--color-neutral-200)",
            opacity: 1 - i * 0.12,
          }}
        />
      ))}
    </div>
  );
}

/** Error state with a working retry; text carries the meaning, colour accents. */
function LoadError({
  what,
  message,
  onRetry,
}: {
  what: string;
  message?: string;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="rounded-md border p-4"
      style={{
        borderColor: "var(--color-error)",
        background: "var(--color-error-subtle)",
        color: "var(--color-text)",
      }}
    >
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="inline-block h-2.5 w-2.5 rounded-full"
          style={{ background: "var(--color-error)" }}
        />
        <p className="text-sm font-semibold">Couldn&apos;t load {what}</p>
      </div>
      <p className="mt-1 text-sm" style={{ color: "var(--color-text-secondary)" }}>
        {message ?? "The backend didn't respond. Check your connection and try again."}
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-3 rounded px-3 py-1.5 text-sm font-medium hover:opacity-90"
        style={{ background: "var(--color-error)", color: "#ffffff" }}
      >
        Try again
      </button>
    </div>
  );
}

/**
 * Same lookup batch as `useLookups`, but this page also needs the error +
 * retry half of the async contract (that hook only exposes isLoading).
 */
function useSubnetLookups(slugs: string[]) {
  const qc = useQueryClient();
  const results = useQueries({
    queries: slugs.map((s) => ({ queryKey: [s], queryFn: () => api.list(s) })),
  });
  const map: Record<string, any[]> = {};
  slugs.forEach((s, i) => (map[s] = (results[i].data as any[]) ?? []));
  const isLoading = results.some((r) => r.isLoading);
  const isError = results.some((r) => r.isError);
  const retry = useCallback(() => {
    slugs.forEach((s) => qc.invalidateQueries({ queryKey: [s] }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slugs.join("|"), qc]);
  return { map, isLoading, isError, retry };
}

// ---------------------------------------------------------------------------

/** Utilisation bar — semantic tokens for the fill in light and dark mode;
 * the paired numbers carry the same fact as text. */
function UtilBar({ pct }: { pct: number }) {
  const fill =
    pct >= 90 ? "var(--color-error)" : pct >= 70 ? "var(--color-warning)" : "var(--color-success)";
  return (
    <span
      aria-hidden="true"
      className="w-24 rounded overflow-hidden inline-block align-middle h-3"
      style={{ background: "var(--color-neutral-200)" }}
    >
      <span className="block h-3" style={{ width: `${Math.min(pct, 100)}%`, background: fill }} />
    </span>
  );
}

function UtilizationCell(p: ICellRendererParams) {
  const subnetId: number | undefined = p.data?.id;
  const hasCidr = Boolean(p.data?.network_cidr);
  const { data: util, isError } = useQuery({
    queryKey: ["utilization", subnetId],
    queryFn: () => api.utilization(subnetId as number),
    enabled: hasCidr && subnetId != null,
    retry: false,
  });
  if (!hasCidr) return <span className="text-xs" style={{ color: "var(--color-text-muted)" }}>no CIDR</span>;
  if (!util)
    return isError ? (
      <span className="text-xs" role="alert" style={{ color: "var(--color-error)" }}>
        utilisation unavailable
      </span>
    ) : (
      <span
        className="text-xs"
        role="status"
        aria-label="Calculating utilisation"
        style={{ color: "var(--color-text-muted)" }}
      >
        …
      </span>
    );
  return (
    <span className="flex items-center gap-2">
      <UtilBar pct={util.utilization_pct} />
      <span className="text-xs" style={{ color: "var(--color-text-secondary)" }}>
        {util.used}/{util.total_usable} ({util.utilization_pct}%)
      </span>
    </span>
  );
}

function NextFreeIpCell(p: ICellRendererParams) {
  const subnetId: number | undefined = p.data?.id;
  const hasCidr = Boolean(p.data?.network_cidr);
  const [nextIp, setNextIp] = useState<string | null>(null);
  const nextMut = useMutation({
    mutationFn: () => api.nextIp(subnetId as number),
    onSuccess: (d: any) => setNextIp(d.next_ip ?? "none free"),
    onError: () => setNextIp("no free IP"),
  });
  return (
    <span>
      <button
        onClick={() => nextMut.mutate()}
        disabled={!hasCidr || subnetId == null}
        aria-label={hasCidr && subnetId != null ? `Get next free IP for subnet ${subnetId}` : "No CIDR — next free IP unavailable"}
        className="px-2 py-1 text-xs rounded hover:opacity-90 disabled:opacity-40"
        style={{ background: "var(--color-info)", color: "#ffffff" }}
      >
        Next free IP
      </button>
      {nextIp && (
        <span
          className="ml-2 font-mono text-sm"
          role="status"
          aria-live="polite"
          style={{ color: "var(--color-success)" }}
        >
          {nextIp}
        </span>
      )}
    </span>
  );
}

const ANCHOR_VALUES = ["from_end", "from_start"];

const REQUIRED_FIELDS = [
  { field: "reserved_count", label: "Reserved Count", hint: "Defaults to 0 — cannot be cleared." },
  { field: "reservation_anchor", label: "Anchor", hint: "Pick from_end or from_start." },
];

function useSubnetColumns(kind: "v4" | "v6"): ColDef[] {
  const { map, isLoading } = useSubnetLookups(["sites", "vlans"]);
  if (isLoading) return [];
  const shared: ColDef[] = [
    roCol("id", "ID", 70),
    textCol("description", "Description", 220),
    textCol("network_cidr", "Network CIDR", 160),
  ];
  const gateway: ColDef[] = kind === "v4" ? [textCol("gateway", "Gateway", 140)] : [];
  const middle: ColDef[] = [
    fkCol("vlan_id", "VLAN", map.vlans),
    fkCol("site_id", "Site", map.sites),
    textCol("range_from", "Range From", 140),
    textCol("range_to", "Range To", 140),
  ];
  const expansion: ColDef[] =
    kind === "v4" ? [textCol("expansion_ceiling", "Expansion Ceiling", 150)] : [];
  const reservation: ColDef[] = [
    numCol("reserved_count", "Reserved Count"),
    selectCol("reservation_anchor", "Anchor", ANCHOR_VALUES),
  ];
  const actions: ColDef[] =
    kind === "v4"
      ? [
          { field: "__utilization", headerName: "Utilisation", editable: false, width: 190, cellRenderer: UtilizationCell },
          { field: "__next_ip", headerName: "Next Free IP", editable: false, width: 190, cellRenderer: NextFreeIpCell },
        ]
      : [];
  return [...shared, ...gateway, ...middle, ...expansion, ...reservation, ...actions];
}

export default function Subnets() {
  const [tab, setTab] = useState<"v4" | "v6">("v4");
  const { map, isLoading, isError, retry } = useSubnetLookups(["sites", "vlans"]);

  // Issue #33 — site scoping for this listing.
  const [siteFilter, setSiteFilter] = useState<number | "">("");
  const v4Columns = useSubnetColumns("v4");
  const v6Columns = useSubnetColumns("v6");

  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-3">Subnets (IPAM)</h1>
        <LoadError what="subnets" onRetry={retry} />
      </div>
    );

  return (
    <div>
      <div className="mb-4">
        <h1 className="text-xl font-semibold mb-1">Subnets (IPAM)</h1>
        <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
          Add, edit, and delete subnets directly in the grid. Live utilisation is
          calculated from IP assignments and role slots. Use “Next free IP” to
          grab the lowest unused address.
        </p>
      </div>

      <div
        className="flex gap-2 mb-3"
        role="group"
        aria-label="Address family"
      >
        <button
          type="button"
          onClick={() => setTab("v4")}
          aria-pressed={tab === "v4"}
          className="px-3 py-1.5 rounded text-sm"
          style={
            tab === "v4"
              ? { background: "var(--color-primary-600)", color: "#ffffff" }
              : { background: "var(--color-neutral-100)", color: "var(--color-text)", border: "1px solid var(--color-border)" }
          }
        >
          IPv4
        </button>
        <button
          type="button"
          onClick={() => setTab("v6")}
          aria-pressed={tab === "v6"}
          className="px-3 py-1.5 rounded text-sm"
          style={
            tab === "v6"
              ? { background: "var(--color-primary-600)", color: "#ffffff" }
              : { background: "var(--color-neutral-100)", color: "var(--color-text)", border: "1px solid var(--color-border)" }
          }
        >
          IPv6
        </button>
      </div>

      {isLoading ? (
        <TableSkeleton label="Loading subnet lookups" />
      ) : tab === "v4" ? (
        v4Columns.length > 0 && (
          <EntityGrid
            resource="subnets-ipv4"
            title="IPv4 Subnets"
            columns={v4Columns}
            newRowDefaults={{ reserved_count: 0, reservation_anchor: "from_end" }}
            requiredFields={REQUIRED_FIELDS}
            toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
            listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
          />
        )
      ) : (
        v6Columns.length > 0 && (
          <EntityGrid
            resource="subnets-ipv6"
            title="IPv6 Subnets"
            columns={v6Columns}
            newRowDefaults={{ reserved_count: 0, reservation_anchor: "from_end" }}
            requiredFields={REQUIRED_FIELDS}
            toolbarExtra={<SiteFilter value={siteFilter} onChange={setSiteFilter} />}
            listParams={siteFilter === "" ? undefined : { site_id: siteFilter }}
          />
        )
      )}
    </div>
  );
}
