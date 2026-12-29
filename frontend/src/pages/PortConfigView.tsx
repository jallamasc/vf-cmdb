import { useState, useMemo, useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { api, Row } from "../api";
import PortConfigDiagramSVG, { DeviceInterfaceRow } from "../components/PortConfigDiagramSVG";
import { RackPort } from "../components/RackDiagramSVG";
import ConnectPanel from "../components/ConnectPanel";
import ConnectionInfoPanel from "../components/ConnectionInfoPanel";
import PortSettingsPanel from "../components/PortSettingsPanel";
import BreadcrumbNav, { ALL, BreadcrumbFilter } from "../components/BreadcrumbNav";
import { CableRow, ConnectionResolution } from "../lib/connections";
import { AnchorRow } from "../lib/anchors";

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
  "network-devices",
  "device-interfaces",
  "network-device-types",
  "stencil-anchors",
  "cables",
  "physical-servers",
  "workstations",
  "power-devices",
  "patch-panels",
  "generic-entities",
];

function nameOf(row: Row | undefined, fallback: string) {
  if (!row) return fallback;
  return (
    row.vf_long_name ||
    row.vf_friendly_name ||
    row.name ||
    row.simple_name ||
    row.code ||
    `${fallback} ${row.id}`
  );
}

const FACE = "front" as const;

/**
 * Phase 4 Task 24 — graphical, breadcrumb-navigable, connection-editable
 * port configuration view for a network device (Requirement 18). Mirrors
 * `PowerDeviceView.tsx`'s structure, narrowing the final breadcrumb level to
 * a specific network device, then rendering its ports via
 * `PortConfigDiagramSVG`. Two independent actions per port: the
 * Connection_Dot (connect/view/edit/remove a cable, Requirement 15) and the
 * gear glyph (edit the port's own configuration fields via
 * `PortSettingsPanel`, Requirement 18.4) — kept as separate components/click
 * targets so the two concerns never collide on one form.
 */
export default function PortConfigView() {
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
    devices,
    allInterfaces,
    deviceTypes,
    allAnchors,
    cables,
    physicalServers,
    workstations,
    powerDevices,
    panels,
    genericEntities,
  ] = listResults.map((r) => r.data as Row[] | undefined);

  const [site, setSite] = useState<Filter>(ALL);
  const [dc, setDc] = useState<Filter>(ALL);
  const [floor, setFloor] = useState<Filter>(ALL);
  const [rack, setRack] = useState<Filter>(ALL);
  const [device, setDevice] = useState<Filter>(ALL);

  const [connectSource, setConnectSource] = useState<{
    port: RackPort;
    editingCable?: CableRow | null;
  } | null>(null);
  const [connectInfo, setConnectInfo] = useState<{
    port: RackPort;
    resolution: ConnectionResolution;
  } | null>(null);
  const [settingsIface, setSettingsIface] = useState<DeviceInterfaceRow | null>(null);

  const [searchParams, setSearchParams] = useSearchParams();
  const appliedDeepLink = useRef(false);

  const dcById = useMemo(() => new Map((datacenters ?? []).map((d) => [d.id, d])), [datacenters]);
  const floorById = useMemo(() => new Map((floors ?? []).map((f) => [f.id, f])), [floors]);
  const siteById = useMemo(() => new Map((sites ?? []).map((s) => [s.id, s])), [sites]);
  const rackById = useMemo(() => new Map((racks ?? []).map((r) => [r.id, r])), [racks]);
  const deviceTypeById = useMemo(
    () => new Map((deviceTypes ?? []).map((t) => [t.id, t])),
    [deviceTypes]
  );

  const ownerById = useMemo(() => {
    const m: Record<string, Map<number, Row>> = {
      "network-devices": new Map((devices ?? []).map((d) => [d.id, d])),
      "physical-servers": new Map((physicalServers ?? []).map((d) => [d.id, d])),
      workstations: new Map((workstations ?? []).map((d) => [d.id, d])),
      "power-devices": new Map((powerDevices ?? []).map((d) => [d.id, d])),
      "patch-panels": new Map((panels ?? []).map((p) => [p.id, p])),
      "generic-entities": new Map((genericEntities ?? []).map((d) => [d.id, d])),
    };
    return m;
  }, [devices, physicalServers, workstations, powerDevices, panels, genericEntities]);

  const describeOwner = (ref: { type: string | null | undefined; id: number | null | undefined }) => {
    if (!ref.type || ref.id == null) return { name: "Unknown device", rackId: null as number | null };
    const row = ownerById[ref.type]?.get(ref.id);
    return { name: nameOf(row, ref.type), rackId: row?.rack_id ?? null };
  };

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

  function deviceMatchesHierarchy(d: Row): boolean {
    if (device !== ALL && d.id !== device) return false;
    if (d.rack_id == null) return false;
    const r = rackById.get(d.rack_id);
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

  const deviceOptions = useMemo(
    () =>
      (devices ?? [])
        .filter((d) => d.rack_id != null && rackById.get(d.rack_id) && rackMatchesHierarchy(rackById.get(d.rack_id)!))
        .map((d) => ({ id: d.id, label: nameOf(d, "Network Device") })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [devices, rackById, site, dc, floor, rack, dcById, floorById]
  );

  useEffect(() => {
    if (appliedDeepLink.current) return;
    const deviceIdParam = searchParams.get("deviceId");
    if (!deviceIdParam) return;
    if (!devices || !racks || !floors || !datacenters) return;
    const targetDevice = devices.find((d) => d.id === Number(deviceIdParam));
    if (!targetDevice) return;
    appliedDeepLink.current = true;
    setDevice(targetDevice.id);
    const targetRack = targetDevice.rack_id != null ? rackById.get(targetDevice.rack_id) : undefined;
    if (targetRack) {
      setRack(targetRack.id);
      const fl = floorById.get(targetRack.datacenter_floor_id);
      const dcParent = fl ? dcById.get(fl.datacenter_id) : undefined;
      if (fl) setFloor(fl.id);
      if (dcParent) setDc(dcParent.id);
      const resolvedSite = targetRack.site_id ?? dcParent?.site_id;
      if (resolvedSite != null) setSite(resolvedSite);
    }
  }, [searchParams, devices, racks, floors, datacenters, rackById, floorById, dcById]);

  useEffect(() => {
    if (!appliedDeepLink.current && device === ALL) return;
    const next = new URLSearchParams(searchParams);
    if (device === ALL) next.delete("deviceId");
    else next.set("deviceId", String(device));
    setSearchParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [device]);

  if (isError)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Port Configuration View</h1>
        <LoadError what="network devices" onRetry={retryAll} />
      </div>
    );
  if (isLoading)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Port Configuration View</h1>
        <TableSkeleton label="Loading network devices" />
      </div>
    );
  if (!devices || devices.length === 0)
    return (
      <div>
        <h1 className="text-xl font-semibold mb-2">Port Configuration View</h1>
        <div
          role="status"
          className="rounded-md border border-dashed p-6 max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          <p className="font-medium" style={{ color: "var(--color-text)" }}>
            No network devices yet
          </p>
          <p className="mt-1 text-sm">
            Add network devices from the Networking &amp; IPAM section — their
            ports will appear here, drillable down to individual connections.
          </p>
        </div>
      </div>
    );

  const shown = devices.filter(deviceMatchesHierarchy);
  // Req 5 — don't render every network device in the organization by
  // default; require the breadcrumb to reach at least Rack level first.
  const hasDrillDownSelection = rack !== ALL || device !== ALL;

  const breadcrumbFor = (d: Row) => {
    const r = d.rack_id != null ? rackById.get(d.rack_id) : undefined;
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
        <h1 className="text-xl font-semibold">Port Configuration View</h1>
        <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
          Each dot is a port. Click a dot to connect/view its cable; click the ⚙ to edit
          the port's own configuration.
        </p>
      </div>

      {/* Requirement 18.1: Breadcrumb_Nav down to a selected network device. */}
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
              setDevice(ALL);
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
              setDevice(ALL);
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
              setDevice(ALL);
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
              setDevice(ALL);
            },
          },
          {
            key: "device",
            label: "Network Device",
            value: device,
            allLabel: "All Devices",
            options: deviceOptions,
            onChange: setDevice,
          },
        ]}
      />
      {hasDrillDownSelection && (
        <p className="text-xs text-slate-500 -mt-3 mb-4">
          Showing <span className="font-semibold">{shown.length}</span> network device
          {shown.length === 1 ? "" : "s"}
        </p>
      )}

      {!hasDrillDownSelection ? (
        <p
          role="status"
          className="rounded-md border border-dashed p-6 text-sm max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          Select a rack (or a specific network device) above to view its diagram.
        </p>
      ) : shown.length === 0 ? (
        <p
          role="status"
          className="rounded-md border border-dashed p-6 text-sm max-w-lg"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}
        >
          No network devices match the selected filters.
        </p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {shown.map((d) => {
            const type = d.device_type_id != null ? deviceTypeById.get(d.device_type_id) : undefined;
            const stencilHref =
              type && type.stencil_url ? api.stencilUrl(`network-device-types-${type.id}`, FACE) : null;
            const anchors = (allAnchors ?? []).filter(
              (a) =>
                a.owner_resource === "network-device-types" &&
                type != null &&
                a.owner_id === type.id &&
                a.face === FACE
            ) as AnchorRow[];
            return (
              <div
                key={d.id}
                className="rounded-lg p-4"
                style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)", boxShadow: "var(--shadow-sm)" }}
              >
                <div className="mb-2 text-[11px] text-slate-500">{breadcrumbFor(d) || "Unassigned location"}</div>
                <PortConfigDiagramSVG
                  device={d}
                  ports={
                    (allInterfaces ?? []).filter(
                      (i) => i.network_device_id === d.id
                    ) as DeviceInterfaceRow[]
                  }
                  stencilHref={stencilHref}
                  anchors={anchors}
                  cables={(cables ?? []) as CableRow[]}
                  onPortClick={(port, resolution) =>
                    resolution.connected
                      ? setConnectInfo({ port, resolution })
                      : setConnectSource({ port })
                  }
                  onSettingsClick={setSettingsIface}
                />
              </div>
            );
          })}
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

      {settingsIface && (
        <PortSettingsPanel iface={settingsIface} onClose={() => setSettingsIface(null)} />
      )}
    </div>
  );
}
