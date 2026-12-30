import { useState, useCallback } from "react";
import { useQuery, useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import type { ColDef, ICellRendererParams } from "ag-grid-community";
import EntityGrid from "../components/EntityGrid";
import SiteFilter from "../components/SiteFilter";
import { api } from "../api";
import { textCol, roCol, numCol, fkCol, selectCol } from "../lib/columns";
import { LoadError, TableSkeleton } from "../components/StatusStates";
import PageHeader from "../components/PageHeader";

/**
 * Phase 5 Task 4 — Subnets used to be a hand-written, entirely read-only pair
 * of tables (no add/edit/delete). It now uses the same `EntityGrid` CRUD
 * pattern as every other section; the backend already supported full CRUD
 * for `subnets-ipv4`/`subnets-ipv6`, only the frontend was a dead end. The
 * two custom, per-row behaviors that don't fit a plain column (live
 * utilization and "next free IP") survive as AG-Grid cell renderers instead
 * of being dropped.
 */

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
      className="w-24 rounded overflow-hidden inline-block align-middle h-3 bg-neutral-200"
      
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
  if (!hasCidr) return <span className="text-xs text-text-muted" >no CIDR</span>;
  if (!util)
    return isError ? (
      <span className="text-xs text-error-text" role="alert" >
        utilisation unavailable
      </span>
    ) : (
      <span
        className="text-xs text-text-muted"
        role="status"
        aria-label="Calculating utilisation"
        
      >
        …
      </span>
    );
  return (
    <span className="flex items-center gap-2">
      <UtilBar pct={util.utilization_pct} />
      <span className="text-xs text-text-secondary" >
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
        className="px-3 py-1.5 text-xs rounded hover:opacity-90 disabled:opacity-40 bg-primary-600 text-white"
        
      >
        Next free IP
      </button>
      {nextIp && (
        <span
          className="ml-2 font-mono text-sm text-success"
          role="status"
          aria-live="polite"
          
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
        <PageHeader title="Subnets (IPAM)" />
        <LoadError what="subnets" onRetry={retry} />
      </div>
    );

  return (
    <div>
      <div className="mb-4">
        <PageHeader title="Subnets (IPAM)" />
        <p className="text-sm text-text-secondary" >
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
          className={
          
            tab === "v4"

              ? "px-3 py-1.5 rounded-md text-sm bg-primary-600 text-white"

              : "px-3 py-1.5 rounded-md text-sm bg-neutral-100 text-text border border-border"

          }
        >
          IPv4
        </button>
        <button
          type="button"
          onClick={() => setTab("v6")}
          aria-pressed={tab === "v6"}
          className={
          
            tab === "v6"

              ? "px-3 py-1.5 rounded-md text-sm bg-primary-600 text-white"

              : "px-3 py-1.5 rounded-md text-sm bg-neutral-100 text-text border border-border"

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
