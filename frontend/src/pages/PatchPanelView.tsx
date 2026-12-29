import { useState, useMemo, useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { api, Row } from "../api";
import PatchPanelDiagramSVG, { PatchPanelPortRow } from "../components/PatchPanelDiagramSVG";
import { RackPort } from "../components/RackDiagramSVG";
import ConnectPanel from "../components/ConnectPanel";
import ConnectionInfoPanel from "../components/ConnectionInfoPanel";
import BreadcrumbNav, { ALL, BreadcrumbFilter } from "../components/BreadcrumbNav";
import { CableRow, ConnectionResolution } from "../lib/connections";

type Filter = BreadcrumbFilter;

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

// Every lookup this page needs, fetched once so loading and error can be
// aggregated into one skeleton / one retry banner.
const RESOURCES = [
  "sites",
  "datacenters",
  "datacenter-floors",
  "racks",
  "patch-panels",
  "patch-panel-ports",
  "cables",
  "network-devices",
  "physical-servers",
  "workstations",
  "power-devices",
  "generic-entities",
];

function nameOf(row: Row | undefined, fallback: string) {
  if (!row) return fallback;
  return (
    row.name ||
    row.simple_name ||
    row.vf_long_name ||
    row.code ||
    `${fallback} ${row.id}`
  );
}

/**
 * Phase 4 Task 21 — graphical, breadcrumb-navigable, connection-editable
 * patch panel view (Requirement 16). Mirrors `RackView.tsx`'s structure with
 * one extra, final breadcrumb level ("Patch Panel") narrowing from a rack
 * down to a specific panel, since a rack can hold more than one.
 */
export default function PatchPanelView() {
  const qc = useQueryClient();
  // Every lookup this page needs, fetched once so loading and error can be
  // aggregated into one skeleton / one retry banner.
  const listResults = useQueries({
    queries: RESOURCES.map((r) => ({ queryKey: [r], queryFn: () => api.list(r) })),
  });
  const isLoading = listResults.some((r) => r.isLoading);
  const isError = listResults.some((r) => r.isError);
  const retryAll = () =>
    RESOURCES.forEach((r) => qc.invalidateQueries({ queryKey: [r] }));

  const [
    sites,
    datacenters,
    floors,
    racks,
    panels,
    allPorts,
    cables,
    networkDevices,
    physicalServers,
    workstations,
    powerDevices,
    genericEntities,
  ] = listResults.map((r) => r.data as Row[] | undefined);

  const [site, setSite] = useState<Filter>(ALL);
  const [dc, setDc] = useState<Filter>(ALL);
  const [floor, setFloor] = useState<Filter>(ALL);
  const [rack, setRack] = useState<Filter>(ALL);
  const [panel, setPanel] = useState<Filter>(ALL);

  const [connectSource, setConnectSource] = useState<{
    port: RackPort;
    editingCable?: CableRow | null;
  } | null>(null);
  const [connectInfo, setConnectInfo] = useState<{
    port: RackPort;
    resolution: ConnectionResolution;
  } | null>(null);

  // Deep link: `?panelId=` pre-selects that panel's full breadcrumb path.
  const [searchParams, setSearchParams] = useSearchParams();
  const appliedDeepLink = useRef(false);

  const dcById = useMemo(() => new Map((datacenters ?? []).map((d) => [d.id, d])), [datacenters]);
  const floorById = useMemo(() => new Map((floors ?? []).map((f) => [f.id, f])), [floors]);
  const siteById = useMemo(() => new Map((sites ?? []).map((s) => [s.id, s])), [sites]);
  const rackById = useMemo(() => new Map((racks ?? []).map((r) => [r.id, r])), [racks]);

  // Owner lookup for the ConnectionInfoPanel's far-end name + jump target.
  const ownerById = useMemo(() => {
    const m: Record<string, Map<number, Row>> = {
      "network-devices": new Map((networkDevices ?? []).map((d) => [d.id, d])),
      "physical-servers": new Map((physicalServers ?? []).map((d) => [d.id, d])),
      workstations: new Map((workstations ?? []).map((d) => [d.id, d])),
      "power-devices": new Map((powerDevices ?? []).map((d) => [d.id, d])),
      "patch-panels": new Map((panels ?? []).map((p) => [p.id, p])),
      "generic-entities": new Map((genericEntities ?? []).map((d) => [d.id, d])),
    };
    return m;
  }, [networkDevices, physicalServers, workstations, powerDevices, panels, genericEntities]);

  const describeOwner = (ref: { type: string | null | undefined; id: number | null | undefined }) => {
    if (!ref.type || ref.id == null) return { name: "Unknown device", rackId: null as number | null };
    const row = ownerById[ref.type]?.get(ref.id);
    return { name: nameOf(row, ref.type), rackId: row?.rack_id ?? null };
  };

  // Whether a rack matches the current site/dc/floor filters (rack level
  // itself is applied separately, same split RackView uses for its options).
  function rackMatchesHierarchy(r: Row): boolean {
    if (rack !== ALL && r.id !== rack) return false;
    if (floor !== ALL && r.datacenter_floor_id !== floor) return false;
    if (dc !== ALL) {
      const fl = floorById.get(r.datacenter_floor_id);
      if (!fl || fl.datacenter_id !== dc) return false;
    }
    if (site !== ALL) {
      const fl = floorById.get(r.datacenter_floor_id);
      const dcParent = fl ? dcById.get(fl.datacenter_id) : undefined;
      const siteViaFloor = dcParent?.site_id;
      if (r.site_id !== site && siteViaFloor !== site) return false;
    }
    return true;
  }

  function panelMatchesHierarchy(p: Row): boolean {
    if (panel !== ALL && p.id !== panel) return false;
    if (p.rack_id == null) return false;
    const r = rackById.get(p.rack_id);
    if (!r) return false;
    return rackMatchesHierarchy(r);
  }

  const dcOptions = useMemo(
    () =>
      (datacenters ?? [])
        .filter((d) => site === ALL || d.site_id === site)
        .map((d) => ({ id: d.id, label: nameOf(d, "Datacenter") })),
    [datacenters, site]
  );

  const floorOptions = useMemo(
    () =>
      (floors ?? [])
        .filter((f) => {
          if (dc !== ALL) return f.datacenter_id === dc;
          if (site !== ALL) {
            const p = dcById.get(f.datacenter_id);
            return p && p.site_id === site;
          }
          return true;
        })
        .map((f) => ({ id: f.id, label: nameOf(f, "Floor") })),
    [floors, dc, site, dcById]
  );

  const rackOptions = useMemo(
    () => (racks ?? []).filter(rackMatchesHierarchy).map((r) => ({ id: r.id, label: nameOf(r, "Rack") })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [racks, site, dc, floor, dcById, floorById]
  );

  const panelOptions = useMemo(
    () =>
      (panels ?? [])
        .filter((p) => p.rack_id != null && rackById.get(p.rack_id) && rackMatchesHierarchy(rackById.get(p.rack_id)!))
        .map((p) => ({ id: p.id, label: nameOf(p, "Panel") })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [panels, rackById, site, dc, floor, rack, dcById, floorById]
  );

  // Deep-link resolution, mirroring RackView's `?rackId=` handling.
  useEffect(() => {
    if (appliedDeepLink.current) return;
    const panelIdParam = searchParams.get("panelId");
    if (!panelIdParam) return;
    if (!panels || !racks || !floors || !datacenters) return;
    const targetPanel = panels.find((p) => p.id === Number(panelIdParam));
    if (!targetPanel) return;
    appliedDeepLink.current = true;
    setPanel(targetPanel.id);
    const targetRack = targetPanel.rack_id != null ? rackById.get(targetPanel.rack_id) : undefined;
    if (targetRack) {
      setRack(targetRack.id);
      const fl = floorById.get(targetRack.datacenter_floor_id);
      const dcParent = fl ? dcById.get(fl.datacenter_id) : undefined;
      if (fl) setFloor(fl.id);
      if (dcParent) setDc(dcParent.id);
      const resolvedSite = targetRack.site_id ?? dcParent?.site_id;
      if (resolvedSite != null) setSite(resolvedSite);
    }
  }, [searchParams, panels, racks, floors, datacenters, rackById, floorById, dcById]);

  useEffect(() => {
    if (!appliedDeepLink.current && panel === ALL) return;
    const next = new URLSearchParams(searchParams);
    if (panel === ALL) next.delete("panelId");
    else next.set("panelId", String(panel));
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [panel]);

  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Patch Panel View</h1>
        <LoadError what="patch panels" onRetry={retryAll} />
      </div>
    );
  if (isLoading)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Patch Panel View</h1>
        <TableSkeleton label="Loading patch panels" />
      </div>
    );
  if (!panels || panels.length === 0)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Patch Panel View</h1>
        <div
          role="status"
          className="rounded-md border border-dashed p-6 max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          <p className="font-medium" style={{ color: "var(--color-text)" }}>
            No patch panels yet
          </p>
          <p className="mt-1 text-sm">
            Add patch panels from the Sites &amp; Physical section — they will
            appear here, drillable down to individual ports.
          </p>
        </div>
      </div>
    );

  const shown = panels.filter(panelMatchesHierarchy);
  // Req 5 — don't render every patch panel in the organization by default;
  // require the breadcrumb to reach at least Rack level first.
  const hasDrillDownSelection = rack !== ALL || panel !== ALL;

  const breadcrumbFor = (p: Row) => {
    const r = p.rack_id != null ? rackById.get(p.rack_id) : undefined;
    const fl = r ? floorById.get(r.datacenter_floor_id) : undefined;
    const dcParent = fl ? dcById.get(fl.datacenter_id) : undefined;
    const st = r ? siteById.get(r.site_id) || (dcParent ? siteById.get(dcParent.site_id) : undefined) : undefined;
    const parts = [
      st ? nameOf(st, "Site") : null,
      dcParent ? nameOf(dcParent, "DC") : null,
      fl ? nameOf(fl, "Floor") : null,
      r ? nameOf(r, "Rack") : null,
    ].filter(Boolean);
    return parts.join(" / ");
  };

  return (
    <div>
      <div className="mb-4">
        <h1 className="text-xl font-semibold">Patch Panel View</h1>
        <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
          Each dot is a patch panel port. Hollow = free, filled = cabled. Click a port
          to connect, edit, or remove its connection.
        </p>
      </div>

      {/* Requirement 16.1: Breadcrumb_Nav down to a selected patch panel. */}
      <BreadcrumbNav
        levels={[
          {
            key: "site",
            label: "Site",
            value: site,
            allLabel: "All Sites",
            options: (sites ?? []).map((s) => ({ id: s.id, label: nameOf(s, "Site") })),
            onChange: (v) => {
              setSite(v);
              setDc(ALL);
              setFloor(ALL);
              setRack(ALL);
              setPanel(ALL);
            },
          },
          {
            key: "datacenter",
            label: "Datacenter",
            value: dc,
            allLabel: "All Datacenters",
            options: dcOptions,
            onChange: (v) => {
              setDc(v);
              setFloor(ALL);
              setRack(ALL);
              setPanel(ALL);
            },
          },
          {
            key: "floor",
            label: "Floor",
            value: floor,
            allLabel: "All Floors",
            options: floorOptions,
            onChange: (v) => {
              setFloor(v);
              setRack(ALL);
              setPanel(ALL);
            },
          },
          {
            key: "rack",
            label: "Rack",
            value: rack,
            allLabel: "All Racks",
            options: rackOptions,
            onChange: (v) => {
              setRack(v);
              setPanel(ALL);
            },
          },
          {
            key: "panel",
            label: "Patch Panel",
            value: panel,
            allLabel: "All Panels",
            options: panelOptions,
            onChange: setPanel,
          },
        ]}
      />
      {hasDrillDownSelection && (
        <p className="text-xs text-slate-500 -mt-3 mb-4">
          Showing <span className="font-semibold">{shown.length}</span> patch panel
          {shown.length === 1 ? "" : "s"}
        </p>
      )}

      {!hasDrillDownSelection ? (
        <p
          role="status"
          className="rounded-md border border-dashed p-6 text-sm max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          Select a rack (or a specific patch panel) above to view its diagram.
        </p>
      ) : shown.length === 0 ? (
        <p
          role="status"
          className="rounded-md border border-dashed p-6 text-sm max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          No patch panels match the selected filters.
        </p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {shown.map((p) => (
            <div
              key={p.id}
              className="rounded-lg p-4"
              style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)", boxShadow: "var(--shadow-sm)" }}
            >
              <div className="mb-2 text-[11px] text-slate-500">{breadcrumbFor(p) || "Unassigned location"}</div>
              <PatchPanelDiagramSVG
                panel={p}
                ports={
                  (allPorts ?? []).filter(
                    (pp) => pp.patch_panel_id === p.id
                  ) as PatchPanelPortRow[]
                }
                cables={(cables ?? []) as CableRow[]}
                stencilHref={p.stencil_url ? api.stencilUrl(`patch-panels-${p.id}`, "front") : null}
                onPortClick={(port, resolution) =>
                  resolution.connected
                    ? setConnectInfo({ port, resolution })
                    : setConnectSource({ port })
                }
              />
            </div>
          ))}
        </div>
      )}

      {connectSource && (
        <ConnectPanel
          source={connectSource.port}
          editingCable={connectSource.editingCable}
          onClose={() => setConnectSource(null)}
        />
      )}

      {connectInfo && (
        <ConnectionInfoPanel
          source={connectInfo.port}
          resolution={connectInfo.resolution}
          farEndOwnerName={
            describeOwner(connectInfo.resolution.farEnd ?? { type: null, id: null }).name
          }
          farEndRackId={
            describeOwner(connectInfo.resolution.farEnd ?? { type: null, id: null }).rackId
          }
          onClose={() => setConnectInfo(null)}
          onEdit={() => {
            setConnectSource({
              port: connectInfo.port,
              editingCable: connectInfo.resolution.cable,
            });
            setConnectInfo(null);
          }}
        />
      )}
    </div>
  );
}
