import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";

const LABELS: Record<string, string> = {
  sites: "Sites",
  racks: "Racks",
  network_devices: "Network Devices",
  physical_servers: "Physical Servers",
  virtual_machines: "Virtual Machines",
  containers_apps: "Containers & Apps",
  workstations: "Workstations",
  vlans: "VLANs",
  subnets_ipv4: "IPv4 Subnets",
  subnets_ipv6: "IPv6 Subnets",
  ip_assignments: "IPs Assigned",
};

// Req 1.1: every dashboard count card navigates to that entity's section.
// Exported so a Vitest can assert every LABELS key resolves to a real route.
export const ROUTE_FOR_COUNT: Record<string, string> = {
  sites: "/sites",
  racks: "/racks",
  network_devices: "/network-devices",
  physical_servers: "/physical-servers",
  virtual_machines: "/virtual-machines",
  containers_apps: "/containers-apps",
  workstations: "/workstations",
  vlans: "/vlans",
  subnets_ipv4: "/subnets",
  subnets_ipv6: "/subnets",
  ip_assignments: "/ip-assignments",
};

// Req 1.2/1.3: recent-change rows carry a raw DB table_name; resolve it to a
// route. Device tables with a FEAT-7 detail dashboard link straight to the
// affected record; everything else links to its listing page (record id is
// not orderable there, but the operator lands in the right section).
const DEVICE_DASHBOARD_TABLES: Record<string, string> = {
  physical_servers: "physical_servers",
  virtual_machines: "virtual_machines",
  workstations: "workstations",
  network_devices: "network_devices",
};

const TABLE_TO_LISTING_ROUTE: Record<string, string> = {
  ...ROUTE_FOR_COUNT,
  cables: "/cables",
  device_interfaces: "/port-config",
  power_devices: "/power",
  patch_panels: "/patch-panels",
  containers_apps: "/containers-apps",
  site_addresses: "/reference-data",
  rack_types: "/reference-data",
  datacenters: "/hierarchy",
  datacenter_floors: "/hierarchy",
  rooms: "/hierarchy",
};

/**
 * Best route for a changelog row. Returns null when the table has no known
 * route, so the caller can render that row as non-interactive (Req 1.3).
 */
export function tableToRoute(tableName: string, recordId: number): string | null {
  const deviceType = DEVICE_DASHBOARD_TABLES[tableName];
  if (deviceType) return `/devices/${deviceType}/${recordId}`;
  return TABLE_TO_LISTING_ROUTE[tableName] ?? null;
}

/* ---------------------------------------------------------------------------
 * Issue #28a — dashboard redesign on the design tokens.
 *
 * The count grid is the primary object: the numbers are the page. The
 * changelog sits under it as supporting evidence. Loading/error/empty are
 * real states (skeleton → content, error → retry), and every interactive
 * element is keyboard reachable with a visible focus ring.
 * ------------------------------------------------------------------------- */

const CARD_FOCUS =
  "rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2";

function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 border border-error bg-error-subtle rounded-md px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
    >
      <p className="text-sm text-text">
        <span className="font-semibold">Could not load the dashboard.</span>{" "}
        <span className="text-text-secondary">{message}</span>
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="shrink-0 rounded-md border border-error bg-surface px-3 py-1.5 text-sm font-medium text-text hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
      >
        Try again
      </button>
    </div>
  );
}

/** Skeleton that mirrors the real page: count cards first, then table rows. */
function DashboardSkeleton() {
  return (
    <div role="status" aria-live="polite">
      <span className="sr-only">Loading dashboard…</span>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        {Array.from({ length: 8 }).map((_, i) => (
          <div key={i} className="vf-skeleton rounded-lg border border-border p-4 h-24" />
        ))}
      </div>
      <div className="bg-surface rounded-lg border border-border overflow-hidden">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="vf-skeleton h-10 border-t border-border first:border-t-0" />
        ))}
      </div>
    </div>
  );
}

export default function Dashboard() {
  const navigate = useNavigate();
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.dashboard(),
  });

  if (isLoading) {
    return (
      <div>
        <h1 className="text-2xl font-semibold text-text mb-1">Dashboard</h1>
        <p className="text-sm text-text-secondary mb-6">
          Virtualfactor infrastructure at a glance.
        </p>
        <DashboardSkeleton />
      </div>
    );
  }
  if (isError) {
    return (
      <div>
        <h1 className="text-2xl font-semibold text-text mb-1">Dashboard</h1>
        <p className="text-sm text-text-secondary mb-6">
          Virtualfactor infrastructure at a glance.
        </p>
        <ErrorBanner message={(error as Error).message} onRetry={() => refetch()} />
      </div>
    );
  }

  const counts = data.counts as Record<string, number>;
  const recent = data.recent_changes as any[];

  return (
    <div>
      <h1 className="text-2xl font-semibold text-text mb-1">Dashboard</h1>
      <p className="text-sm text-text-secondary mb-6">
        Virtualfactor infrastructure at a glance.
      </p>

      {/* Primary object: the inventory counts. Each card is one focusable link. */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        {Object.entries(LABELS).map(([key, label]) => {
          const route = ROUTE_FOR_COUNT[key];
          const breakdown = (data.breakdowns as Record<string, Record<string, number>> | undefined)?.[key];
          const card = (
            <div className="bg-surface rounded-lg border border-border p-4 h-full shadow-sm">
              <div className="text-3xl font-bold text-primary-700 tabular-nums">
                {counts[key] ?? 0}
              </div>
              <div className="text-sm text-text-secondary mt-1 font-medium">{label}</div>
              {breakdown && Object.keys(breakdown).length > 0 && (
                <ul className="mt-2 pt-2 border-t border-border space-y-0.5">
                  {Object.entries(breakdown).map(([k, v]) => (
                    <li key={k} className="text-xs text-text-muted flex justify-between gap-2">
                      <span className="truncate">{k}</span>
                      <span className="font-medium text-text-secondary tabular-nums">{v}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
          return (
            <div key={key} className="block">
              {route ? (
                <Link
                  to={route}
                  className={`block h-full transition hover:shadow-md hover:-translate-y-0.5 ${CARD_FOCUS}`}
                  title={`Open ${label}`}
                  aria-label={`${label}: ${counts[key] ?? 0} records. Open ${label}.`}
                >
                  {card}
                </Link>
              ) : (
                card
              )}
            </div>
          );
        })}
      </div>

      <h2 className="text-lg font-semibold text-text mb-3">Recent Changes</h2>
      <div className="bg-surface rounded-lg border border-border overflow-hidden shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-surface-raised text-text-secondary">
            <tr>
              <th scope="col" className="text-left px-3 py-2 font-medium">When</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Table</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Record</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Field</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Old → New</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Source</th>
            </tr>
          </thead>
          <tbody>
            {recent.length === 0 && (
              <tr>
                <td colSpan={6} className="px-3 py-4">
                  <div className="vf-empty-state">
                    <p className="text-sm font-medium">No changes recorded yet.</p>
                    <p className="text-xs mt-1">
                      Every create, update and delete made through the app is listed
                      here automatically.
                    </p>
                  </div>
                </td>
              </tr>
            )}
            {recent.map((c) => {
              const route = tableToRoute(c.table_name, c.record_id);
              const rowClass =
                "border-t border-border" + (route ? " hover:bg-surface-raised cursor-pointer" : "");
              const cells = (
                <>
                  <td className="px-3 py-2 whitespace-nowrap text-text-secondary">
                    {new Date(c.changed_at).toLocaleString()}
                  </td>
                  <td className="px-3 py-2 text-text">{c.table_name}</td>
                  <td className="px-3 py-2 text-text-secondary tabular-nums">
                    {route ? (
                      <Link
                        to={route}
                        className="rounded text-primary-700 font-medium underline decoration-transparent hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
                        title={`Open ${c.table_name} #${c.record_id}`}
                      >
                        {c.record_id}
                      </Link>
                    ) : (
                      c.record_id
                    )}
                  </td>
                  <td className="px-3 py-2 font-mono text-xs text-text-secondary">{c.field_name}</td>
                  <td className="px-3 py-2">
                    {/* Old/new are data, not status colours — old value is
                        muted, new value carries the weight. The cell states
                        both sides in words for screen readers. */}
                    <span aria-label={`Old: ${c.old_value ?? "empty"}`} className="text-text-muted line-through">
                      {c.old_value ?? "∅"}
                    </span>{" "}
                    <span aria-hidden="true" className="text-text-muted">→</span>{" "}
                    <span aria-label={`New: ${c.new_value ?? "empty"}`} className="text-text font-medium">
                      {c.new_value ?? "∅"}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <span className="px-2 py-0.5 rounded bg-surface-raised text-xs text-text-secondary">
                      {c.change_source}
                    </span>
                  </td>
                </>
              );
              if (!route) {
                return <tr key={c.id} className={rowClass}>{cells}</tr>;
              }
              return (
                <tr
                  key={c.id}
                  className={rowClass}
                  onClick={() => navigate(route)}
                  title={`Open ${c.table_name} #${c.record_id}`}
                >
                  {cells}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
