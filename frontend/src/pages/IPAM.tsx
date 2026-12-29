import { useEffect, useMemo, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, Row } from "../api";
import { lookupLabel } from "../lib/columns";

// The next-reserved endpoint historically returned the address under different
// keys; accept either so the UI stays robust.
function extractNextIp(d: any): string {
  return (d?.ip ?? d?.next_reserved_ip ?? "") as string;
}

/**
 * Site scoping rule (BUG-B).
 *
 * A record is visible when: no site is selected ("All sites"), the record
 * belongs to the selected site, OR the record has no site at all. Rows with
 * ``site_id = NULL`` (legacy / imported data) must never disappear silently —
 * that is exactly what made the IPAM page look empty.
 */
function inSiteScope(row: Row, siteId: number | null): boolean {
  return siteId == null || row.site_id === siteId || row.site_id == null;
}

/** Human label for a site id; unassigned rows are called out explicitly. */
function siteLabel(sites: Row[], id: number | null | undefined): string {
  if (id == null) return "unassigned";
  const s = sites.find((x) => x.id === id);
  return s ? lookupLabel(s) : `Site #${id}`;
}

// Column counts of the segment tables (kept next to the headers so the
// expandable reservation rows always span the full width).
// Req 7.1: Description is now the first column in both tables — IPv4 gains a
// Description column it did not show before, so its count grows by one.
const IPV4_COLS = 11;
const IPV6_COLS = 8;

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
      <div className="flex items-center gap-2 mb-1" aria-hidden="true">
        {[38, 26, 30].map((w, i) => (
          <div
            key={i}
            className="h-3 rounded animate-pulse"
            style={{ width: `${w}%`, background: "var(--color-neutral-200)" }}
          />
        ))}
      </div>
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

// ---------------------------------------------------------------------------
// Small presentational helpers
// ---------------------------------------------------------------------------

/**
 * Utilisation bar — the fill colour comes from the semantic tokens (success →
 * warning → error) in both light and dark mode; the numbers next to it carry
 * the same information as text so colour is never the only carrier.
 */
function UtilBar({ pct }: { pct: number }) {
  const fill =
    pct >= 90 ? "var(--color-error)" : pct >= 70 ? "var(--color-warning)" : "var(--color-success)";
  return (
    <span className="inline-flex items-center gap-2 align-middle">
      <span
        aria-hidden="true"
        className="w-32 rounded overflow-hidden inline-block h-3"
        style={{ background: "var(--color-neutral-200)" }}
      >
        <span className="block h-3" style={{ width: `${Math.min(pct, 100)}%`, background: fill }} />
      </span>
    </span>
  );
}

/** Status pill: subtle semantic background + a dot; label text does the naming. */
function StatusPill({ tone, children }: { tone: "success" | "warning" | "error" | "neutral"; children: React.ReactNode }) {
  const varName =
    tone === "success"
      ? "--color-success"
      : tone === "warning"
        ? "--color-warning"
        : tone === "error"
          ? "--color-error"
          : "--color-neutral-400";
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded px-1.5 py-0.5 text-xs font-medium"
      style={{
        background:
          tone === "neutral" ? "var(--color-neutral-100)" : `var(--color-${tone}-subtle)`,
        color: "var(--color-text)",
      }}
    >
      <span
        aria-hidden="true"
        className="inline-block h-1.5 w-1.5 rounded-full"
        style={{ background: `var(${varName})` }}
      />
      {children}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Reservation manager (expandable per IPv4/IPv6 segment)
// ---------------------------------------------------------------------------
function ReservationManager({
  subnetId,
  family,
}: {
  subnetId: number;
  family: "ipv4" | "ipv6";
}) {
  const qc = useQueryClient();
  const addrKey = family === "ipv4" ? "ipv4_address" : "ipv6_address";
  const [addr, setAddr] = useState("");
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const {
    data: reservations,
    isLoading,
    isError,
  } = useQuery({
    queryKey: ["reservations", family, subnetId],
    queryFn: () => api.reservations(subnetId, family),
  });

  // Pre-populate the IP field with the suggested next reserved address when the
  // manager opens. On failure (e.g. subnet has no CIDR) leave the field empty
  // so the user can type manually — never fall back to a hardcoded IP.
  useEffect(() => {
    let active = true;
    api
      .nextReserved(subnetId, family)
      .then((d: any) => {
        if (active) setAddr((cur) => (cur ? cur : extractNextIp(d)));
      })
      .catch(() => {
        /* no CIDR / no free address — leave the field empty */
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subnetId, family]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["reservations", family, subnetId] });
    qc.invalidateQueries({ queryKey: ["utilization", subnetId] });
  };

  const addMut = useMutation({
    mutationFn: () =>
      api.createReservation(subnetId, { [addrKey]: addr, label: label || null }, family),
    onSuccess: () => {
      setAddr("");
      setLabel("");
      setErr(null);
      invalidate();
    },
    onError: (e: any) => setErr(String(e.message ?? e)),
  });

  const delMut = useMutation({
    mutationFn: (id: number) => api.deleteReservation(subnetId, id, family),
    onSuccess: invalidate,
    onError: (e: any) => setErr(String(e.message ?? e)),
  });

  const suggestMut = useMutation({
    mutationFn: () => api.nextReserved(subnetId, family),
    onSuccess: (d: any) => {
      setAddr(extractNextIp(d));
      setErr(null);
    },
    onError: (e: any) => setErr(String(e.message ?? e)),
  });

  return (
    <div
      className="px-4 py-3"
      style={{ background: "var(--color-surface-raised)", borderTop: "1px solid var(--color-border)" }}
    >
      <div className="mb-2 text-xs font-semibold" style={{ color: "var(--color-text-secondary)" }}>
        Reserved pool ({family.toUpperCase()})
      </div>
      {isLoading ? (
        <TableSkeleton label={`Loading ${family.toUpperCase()} reservations`} />
      ) : isError ? (
        <LoadError
          what={`${family.toUpperCase()} reservations`}
          onRetry={() => invalidate()}
        />
      ) : (
        <table className="w-full text-sm mb-3">
          <thead>
            <tr style={{ color: "var(--color-text-secondary)" }}>
              <th scope="col" className="text-left px-2 py-1 font-medium">Address</th>
              <th scope="col" className="text-left px-2 py-1 font-medium">Label</th>
              <th scope="col" className="text-left px-2 py-1 font-medium">Role</th>
              <th scope="col" className="text-left px-2 py-1 font-medium">Locked</th>
              <th scope="col" className="px-2 py-1">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(reservations ?? []).length === 0 && (
              <tr>
                <td colSpan={5} className="px-2 py-2 text-xs" style={{ color: "var(--color-text-muted)" }}>
                  No reservations yet.
                </td>
              </tr>
            )}
            {(reservations ?? []).map((r) => (
              <tr key={r.id} style={{ borderTop: "1px solid var(--color-border)" }}>
                <td className="px-2 py-1 font-mono text-xs">{r[addrKey] ?? "—"}</td>
                <td className="px-2 py-1">{r.label ?? "—"}</td>
                <td className="px-2 py-1" style={{ color: "var(--color-text-secondary)" }}>{r.role}</td>
                <td className="px-2 py-1">
                  {r.is_locked ? (
                    <StatusPill tone="neutral">locked</StatusPill>
                  ) : (
                    <span style={{ color: "var(--color-text-muted)" }} aria-label="Not locked">—</span>
                  )}
                </td>
                <td className="px-2 py-1 text-right">
                  <button
                    onClick={() => delMut.mutate(r.id)}
                    disabled={r.is_locked}
                    aria-label={
                      r.is_locked
                        ? "Locked reservations cannot be deleted"
                        : `Delete reservation ${r[addrKey] ?? r.id}`
                    }
                    title={r.is_locked ? "Locked reservations cannot be deleted" : undefined}
                    className="px-2 py-0.5 text-xs rounded hover:opacity-90 disabled:opacity-30"
                    style={{ background: "var(--color-error)", color: "#ffffff" }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          addMut.mutate();
        }}
      >
        <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          Address
          <input
            value={addr}
            onChange={(e) => setAddr(e.target.value)}
            placeholder={family === "ipv4" ? "IPv4 address" : "IPv6 address"}
            className="px-2 py-1 rounded text-sm font-mono w-44"
            style={{
              border: "1px solid var(--color-border)",
              background: "var(--color-surface)",
              color: "var(--color-text)",
            }}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          Label
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Optional"
            className="px-2 py-1 rounded text-sm w-44"
            style={{
              border: "1px solid var(--color-border)",
              background: "var(--color-surface)",
              color: "var(--color-text)",
            }}
          />
        </label>
        <button
          type="button"
          onClick={() => suggestMut.mutate()}
          className="px-2 py-1 text-xs rounded"
          style={{
            background: "var(--color-neutral-100)",
            color: "var(--color-text)",
            border: "1px solid var(--color-border)",
          }}
        >
          Suggest next
        </button>
        <button
          type="submit"
          disabled={!addr}
          className="px-3 py-1 text-xs rounded disabled:opacity-40"
          style={{ background: "var(--color-success)", color: "#0b3b2a" }}
        >
          Add reservation
        </button>
      </form>
      <div aria-live="assertive">
        {err && (
          <p className="mt-2 text-xs" role="alert" style={{ color: "var(--color-error)" }}>
            {err}
          </p>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// IPv4 segment row (with utilisation + expandable reservations)
// ---------------------------------------------------------------------------
function Ipv4SegmentRow({
  subnet,
  vlanLabel,
  site,
}: {
  subnet: Row;
  vlanLabel: string;
  site: string;
}) {
  const [open, setOpen] = useState(false);
  const hasCidr = Boolean(subnet.network_cidr);
  const { data: util } = useQuery({
    queryKey: ["utilization", subnet.id],
    queryFn: () => api.utilization(subnet.id),
    enabled: hasCidr,
    retry: false,
  });
  const detailId = `ipam-reservations-${subnet.id}`;
  return (
    <>
      <tr style={{ borderTop: "1px solid var(--color-border)" }}>
        <td className="px-3 py-2 text-sm" style={{ color: "var(--color-text-secondary)" }}>
          {subnet.description ?? "—"}
        </td>
        <td className="px-3 py-2 font-mono text-sm">{subnet.network_cidr ?? "—"}</td>
        <td className="px-3 py-2 font-mono text-xs">{subnet.gateway ?? "—"}</td>
        <td className="px-3 py-2">{vlanLabel}</td>
        <td className="px-3 py-2 text-xs">
          {subnet.site_id == null ? (
            <span className="italic" style={{ color: "var(--color-warning)" }}>
              {site}
            </span>
          ) : (
            <span style={{ color: "var(--color-text-secondary)" }}>{site}</span>
          )}
        </td>
        {/* BUG-D: Excel-imported range / expansion fields */}
        <td className="px-3 py-2 font-mono text-xs">{subnet.range_from ?? "—"}</td>
        <td className="px-3 py-2 font-mono text-xs">{subnet.range_to ?? "—"}</td>
        <td className="px-3 py-2 font-mono text-xs">
          {subnet.expansion_ceiling ?? "—"}
        </td>
        <td className="px-3 py-2 whitespace-nowrap">
          {util ? (
            <span className="flex items-center gap-2">
              <UtilBar pct={util.utilization_pct} />
              <span className="text-xs" style={{ color: "var(--color-text-secondary)" }}>
                {util.used}/{util.total_usable} ({util.utilization_pct}%)
              </span>
            </span>
          ) : (
            <span
              className="text-xs"
              role="status"
              aria-label={hasCidr ? "Calculating utilisation" : "No CIDR — utilisation unavailable"}
              style={{ color: "var(--color-text-muted)" }}
            >
              {hasCidr ? "…" : "no CIDR"}
            </span>
          )}
        </td>
        <td className="px-3 py-2 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          {util
            ? `${util.reserved_used}/${util.reserved_count}`
            : `0/${subnet.reserved_count ?? 0}`}
          <span style={{ color: "var(--color-text-muted)" }}> · {subnet.reservation_anchor ?? "from_end"}</span>
        </td>
        <td className="px-3 py-2">
          <button
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            aria-controls={detailId}
            className="px-2 py-1 text-xs rounded hover:opacity-90"
            style={{ background: "var(--color-info)", color: "#ffffff" }}
          >
            {open ? "Hide" : "Manage"}
          </button>
        </td>
      </tr>
      {open && (
        <tr id={detailId}>
          <td colSpan={IPV4_COLS} className="p-0">
            <ReservationManager subnetId={subnet.id} family="ipv4" />
          </td>
        </tr>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// IPv6 segment row (collapsible reservations)
// ---------------------------------------------------------------------------
function Ipv6SegmentRow({
  subnet,
  vlanLabel,
  site,
}: {
  subnet: Row;
  vlanLabel: string;
  site: string;
}) {
  const [open, setOpen] = useState(false);
  const detailId = `ipam-reservations-v6-${subnet.id}`;
  return (
    <>
      <tr style={{ borderTop: "1px solid var(--color-border)" }}>
        <td className="px-3 py-2 text-sm" style={{ color: "var(--color-text-secondary)" }}>
          {subnet.description ?? "—"}
        </td>
        <td className="px-3 py-2 font-mono text-xs">{subnet.network_cidr ?? "—"}</td>
        <td className="px-3 py-2">{vlanLabel}</td>
        <td className="px-3 py-2 text-xs">
          {subnet.site_id == null ? (
            <span className="italic" style={{ color: "var(--color-warning)" }}>
              {site}
            </span>
          ) : (
            <span style={{ color: "var(--color-text-secondary)" }}>{site}</span>
          )}
        </td>
        {/* BUG-D: range fields from the imported data */}
        <td className="px-3 py-2 font-mono text-xs">{subnet.range_from ?? "—"}</td>
        <td className="px-3 py-2 font-mono text-xs">{subnet.range_to ?? "—"}</td>
        <td className="px-3 py-2 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          {subnet.reserved_count ?? 0} · {subnet.reservation_anchor ?? "from_end"}
        </td>
        <td className="px-3 py-2">
          <button
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            aria-controls={detailId}
            className="px-2 py-1 text-xs rounded hover:opacity-90"
            style={{ background: "var(--color-info)", color: "#ffffff" }}
          >
            {open ? "Hide" : "Manage"}
          </button>
        </td>
      </tr>
      {open && (
        <tr id={detailId}>
          <td colSpan={IPV6_COLS} className="p-0">
            <ReservationManager subnetId={subnet.id} family="ipv6" />
          </td>
        </tr>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// VLANs tab (site-scoped, with quick-add)
// ---------------------------------------------------------------------------
function VlansTab({ siteId }: { siteId: number | null }) {
  const qc = useQueryClient();
  const {
    data: vlans,
    isLoading,
    isError,
  } = useQuery({ queryKey: ["vlans"], queryFn: () => api.list("vlans") });
  const [vlanId, setVlanId] = useState("");
  const [name, setName] = useState("");
  const [zone, setZone] = useState("");
  const [err, setErr] = useState<string | null>(null);

  // BUG-B: never hide VLANs whose site is unset — show them in every scope.
  const scoped = useMemo(
    () => (vlans ?? []).filter((v) => inSiteScope(v, siteId)),
    [vlans, siteId],
  );

  const addMut = useMutation({
    mutationFn: () =>
      api.create("vlans", {
        vlan_id: vlanId ? Number(vlanId) : null,
        name: name || null,
        zone: zone || null,
        site_id: siteId,
      }),
    onSuccess: () => {
      setVlanId("");
      setName("");
      setZone("");
      setErr(null);
      qc.invalidateQueries({ queryKey: ["vlans"] });
    },
    onError: (e: any) => setErr(String(e.message ?? e)),
  });

  if (isError)
    return (
      <LoadError
        what="VLANs"
        onRetry={() => qc.invalidateQueries({ queryKey: ["vlans"] })}
      />
    );

  return (
    <div>
      <div
        className="rounded-md overflow-x-auto mb-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)" }}
      >
        {isLoading ? (
          <TableSkeleton label="Loading VLANs" />
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr
                style={{ background: "var(--color-surface-raised)", color: "var(--color-text-secondary)" }}
              >
                <th scope="col" className="text-left px-3 py-2 font-medium">VLAN ID</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Name</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Zone</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Description</th>
              </tr>
            </thead>
            <tbody>
              {scoped.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-3 py-4 text-sm" style={{ color: "var(--color-text-muted)" }}>
                    No VLANs for this site yet — add one below.
                  </td>
                </tr>
              )}
              {scoped.map((v) => (
                <tr key={v.id} style={{ borderTop: "1px solid var(--color-border)" }}>
                  <td className="px-3 py-2 font-mono">{v.vlan_id ?? "—"}</td>
                  <td className="px-3 py-2">{v.name ?? "—"}</td>
                  <td className="px-3 py-2">{v.zone ?? "—"}</td>
                  <td className="px-3 py-2" style={{ color: "var(--color-text-secondary)" }}>
                    {v.description ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <p className="text-xs mb-2" role="status" aria-live="polite" style={{ color: "var(--color-text-muted)" }}>
        {scoped.length} VLAN{scoped.length === 1 ? "" : "s"} in scope
      </p>

      <div
        className="rounded-md p-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)" }}
      >
        <div className="text-sm font-semibold mb-2" style={{ color: "var(--color-text)" }}>
          Quick-add VLAN
        </div>
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            addMut.mutate();
          }}
        >
          <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
            VLAN ID
            <input
              value={vlanId}
              onChange={(e) => setVlanId(e.target.value)}
              className="px-2 py-1 rounded text-sm w-28"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="px-2 py-1 rounded text-sm w-48"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
          </label>
          <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
            Zone
            <input
              value={zone}
              onChange={(e) => setZone(e.target.value)}
              className="px-2 py-1 rounded text-sm w-32"
              style={{
                border: "1px solid var(--color-border)",
                background: "var(--color-surface)",
                color: "var(--color-text)",
              }}
            />
          </label>
          <button
            type="submit"
            disabled={!siteId || !vlanId}
            className="px-3 py-1 text-sm rounded disabled:opacity-40"
            style={{ background: "var(--color-success)", color: "#0b3b2a" }}
          >
            Add VLAN
          </button>
        </form>
        <div aria-live="polite">
          {!siteId && (
            <p className="mt-2 text-xs" style={{ color: "var(--color-warning)" }}>
              Select a site first.
            </p>
          )}
          {err && (
            <p className="mt-2 text-xs" role="alert" style={{ color: "var(--color-error)" }}>
              {err}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Segments tab (IPv4 primary + IPv6 collapsible)
// ---------------------------------------------------------------------------
function SegmentsTab({
  siteId,
  sites,
  onRetry,
}: {
  siteId: number | null;
  sites: Row[];
  onRetry: () => void;
}) {
  const {
    data: v4,
    isLoading: loading4,
    isError: error4,
  } = useQuery({ queryKey: ["subnets-ipv4"], queryFn: () => api.list("subnets-ipv4") });
  const {
    data: v6,
    isLoading: loading6,
    isError: error6,
  } = useQuery({ queryKey: ["subnets-ipv6"], queryFn: () => api.list("subnets-ipv6") });
  const { data: vlans, isLoading: loadingVlans } = useQuery({
    queryKey: ["vlans"],
    queryFn: () => api.list("vlans"),
  });
  const [showV6, setShowV6] = useState(false);
  const v6Id = "ipam-ipv6-segments";

  if (error4 || error6)
    return (
      <LoadError
        what="IP segments"
        onRetry={onRetry}
      />
    );

  const vlanLabel = (id: number | null) => {
    const v = (vlans ?? []).find((x) => x.id === id);
    return v ? `${v.vlan_id ?? ""} ${v.name ?? ""}`.trim() : "—";
  };

  // BUG-B: unassigned (site_id = NULL) segments stay visible in every scope.
  const scoped4 = (v4 ?? []).filter((s) => inSiteScope(s, siteId));
  const scoped6 = (v6 ?? []).filter((s) => inSiteScope(s, siteId));
  const hidden4 = (v4 ?? []).length - scoped4.length;
  const hidden6 = (v6 ?? []).length - scoped6.length;

  if (loading4 || loading6 || loadingVlans)
    return <TableSkeleton label="Loading IP segments" />;

  return (
    <div>
      <p className="text-xs mb-2" role="status" aria-live="polite" style={{ color: "var(--color-text-muted)" }}>
        {scoped4.length} IPv4 segment{scoped4.length === 1 ? "" : "s"} in scope
      </p>
      <div
        className="rounded-md overflow-x-auto mb-4"
        style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)" }}
      >
        <table className="w-full text-sm">
          <thead>
            <tr
              style={{ background: "var(--color-surface-raised)", color: "var(--color-text-secondary)" }}
            >
              <th scope="col" className="text-left px-3 py-2 font-medium">Description</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Network</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Gateway</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">VLAN</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Site</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Range from</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Range to</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Expansion ceiling</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Utilisation</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Reserved (used/ceiling · anchor)</th>
              <th scope="col" className="text-left px-3 py-2 font-medium">Reservations</th>
            </tr>
          </thead>
          <tbody>
            {scoped4.length === 0 && (
              <tr>
                <td colSpan={IPV4_COLS} className="px-3 py-4 text-sm" style={{ color: "var(--color-text-muted)" }}>
                  No IPv4 segments for this site yet.
                  {hidden4 > 0 &&
                    ` ${hidden4} segment(s) belong to another site — switch to “All sites” to see them.`}
                </td>
              </tr>
            )}
            {scoped4.map((s) => (
              <Ipv4SegmentRow
                key={s.id}
                subnet={s}
                vlanLabel={vlanLabel(s.vlan_id)}
                site={siteLabel(sites, s.site_id)}
              />
            ))}
          </tbody>
        </table>
      </div>
      {scoped4.length > 0 && hidden4 > 0 && (
        <p className="text-xs mb-3" style={{ color: "var(--color-text-muted)" }}>
          {hidden4} IPv4 segment(s) from other sites are hidden — switch to “All
          sites” to see every segment.
        </p>
      )}

      <button
        type="button"
        onClick={() => setShowV6((o) => !o)}
        aria-expanded={showV6}
        aria-controls={v6Id}
        className="text-sm rounded px-1 py-0.5 -ml-1"
        style={{ color: "var(--color-info)" }}
      >
        {showV6 ? "▼" : "▶"} IPv6 segments ({scoped6.length})
      </button>
      {showV6 && (
        <div
          id={v6Id}
          className="rounded-md overflow-x-auto"
          style={{ border: "1px solid var(--color-border)", background: "var(--color-surface)" }}
        >
          <table className="w-full text-sm">
            <thead>
              <tr
                style={{ background: "var(--color-surface-raised)", color: "var(--color-text-secondary)" }}
              >
                <th scope="col" className="text-left px-3 py-2 font-medium">Description</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Network</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">VLAN</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Site</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Range from</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Range to</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Reserved · anchor</th>
                <th scope="col" className="text-left px-3 py-2 font-medium">Reservations</th>
              </tr>
            </thead>
            <tbody>
              {scoped6.length === 0 && (
                <tr>
                  <td colSpan={IPV6_COLS} className="px-3 py-4 text-sm" style={{ color: "var(--color-text-muted)" }}>
                    No IPv6 segments for this site yet.
                    {hidden6 > 0 &&
                      ` ${hidden6} segment(s) belong to another site — switch to “All sites” to see them.`}
                  </td>
                </tr>
              )}
              {scoped6.map((s) => (
                <Ipv6SegmentRow
                  key={s.id}
                  subnet={s}
                  vlanLabel={vlanLabel(s.vlan_id)}
                  site={siteLabel(sites, s.site_id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------
export default function IPAM() {
  const qc = useQueryClient();
  const {
    data: sites,
    isLoading: sitesLoading,
    isError: sitesError,
  } = useQuery({ queryKey: ["sites"], queryFn: () => api.list("sites") });
  const { data: v4 } = useQuery({
    queryKey: ["subnets-ipv4"],
    queryFn: () => api.list("subnets-ipv4"),
  });
  const { data: v6 } = useQuery({
    queryKey: ["subnets-ipv6"],
    queryFn: () => api.list("subnets-ipv6"),
  });
  // ``null`` means "All sites". The user's choice always wins once made.
  const [siteId, setSiteId] = useState<number | null>(null);
  const [siteChosen, setSiteChosen] = useState(false);
  const [tab, setTab] = useState<"vlans" | "segments">("segments");

  const siteList = sites ?? [];

  const retryAll = () => {
    ["sites", "subnets-ipv4", "subnets-ipv6", "vlans"].forEach((k) =>
      qc.invalidateQueries({ queryKey: [k] })
    );
  };

  // How many segments each site owns — used both for the smart default and to
  // annotate the dropdown so an empty test site is obvious.
  const segmentCounts = useMemo(() => {
    const counts = new Map<number, number>();
    [...(v4 ?? []), ...(v6 ?? [])].forEach((s) => {
      if (s.site_id != null)
        counts.set(s.site_id, (counts.get(s.site_id) ?? 0) + 1);
    });
    return counts;
  }, [v4, v6]);

  // BUG-B: default to the site that actually holds the most segments instead
  // of blindly picking sites[0] (which could be an empty QA artifact). If no
  // site owns any segment we stay on "All sites" so nothing is hidden.
  useEffect(() => {
    if (siteChosen || siteId != null) return;
    if (segmentCounts.size === 0) return;
    let best: number | null = null;
    let bestCount = 0;
    segmentCounts.forEach((count, id) => {
      if (count > bestCount) {
        best = id;
        bestCount = count;
      }
    });
    if (best != null) setSiteId(best);
  }, [segmentCounts, siteChosen, siteId]);

  const effectiveSite = siteId;
  const unassignedSegments = [...(v4 ?? []), ...(v6 ?? [])].filter(
    (s) => s.site_id == null,
  ).length;

  if (sitesError)
    return (
      <div className="p-4">
        <h1 className="text-xl font-semibold mb-3">IPAM by Site</h1>
        <LoadError what="sites" onRetry={retryAll} />
      </div>
    );

  if (sitesLoading)
    return (
      <div className="p-4">
        <h1 className="text-xl font-semibold mb-3">IPAM by Site</h1>
        <TableSkeleton label="Loading IPAM" />
      </div>
    );

  return (
    <div>
      <div className="mb-4">
        <h1 className="text-xl font-semibold mb-1">IPAM by Site</h1>
        <p className="text-sm" style={{ color: "var(--color-text-secondary)" }}>
          VLANs and IP segments scoped per site. Manage each segment&apos;s reserved
          pool (gateway auto-reserved &amp; locked), with anchor-aware “suggest
          next” allocation.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3 mb-4">
        <label className="flex flex-col gap-1 text-xs" style={{ color: "var(--color-text-secondary)" }}>
          Site
          <select
            value={effectiveSite ?? ""}
            onChange={(e) => {
              setSiteChosen(true);
              setSiteId(e.target.value ? Number(e.target.value) : null);
            }}
            className="px-3 py-1.5 rounded text-sm"
            style={{
              border: "1px solid var(--color-border)",
              background: "var(--color-surface)",
              color: "var(--color-text)",
            }}
          >
            <option value="">All sites</option>
            {siteList.map((s) => (
              <option key={s.id} value={s.id}>
                {lookupLabel(s)} ({segmentCounts.get(s.id) ?? 0} segments)
              </option>
            ))}
          </select>
        </label>
        {unassignedSegments > 0 && (
          <p className="text-xs" style={{ color: "var(--color-warning)" }}>
            {unassignedSegments} segment(s) have no site yet — they are listed in
            every scope until a site is assigned.
          </p>
        )}

        <div className="flex gap-2 ml-auto" role="group" aria-label="IPAM sections">
          <button
            type="button"
            onClick={() => setTab("segments")}
            aria-pressed={tab === "segments"}
            className="px-3 py-1.5 rounded text-sm"
            style={
              tab === "segments"
                ? { background: "var(--color-primary-600)", color: "#ffffff" }
                : {
                    background: "var(--color-neutral-100)",
                    color: "var(--color-text)",
                    border: "1px solid var(--color-border)",
                  }
            }
          >
            Segments
          </button>
          <button
            type="button"
            onClick={() => setTab("vlans")}
            aria-pressed={tab === "vlans"}
            className="px-3 py-1.5 rounded text-sm"
            style={
              tab === "vlans"
                ? { background: "var(--color-primary-600)", color: "#ffffff" }
                : {
                    background: "var(--color-neutral-100)",
                    color: "var(--color-text)",
                    border: "1px solid var(--color-border)",
                  }
            }
          >
            VLANs
          </button>
        </div>
      </div>

      {tab === "segments" ? (
        <SegmentsTab siteId={effectiveSite} sites={siteList} onRetry={retryAll} />
      ) : (
        <VlansTab siteId={effectiveSite} />
      )}
    </div>
  );
}
