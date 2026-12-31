// Issue #24 slice D — the Provisioning UI (ADR-003 §3/§4/§5).
//
// What this page is honest about, up front:
//
// * Nothing boots unattended until a MAC is claimed. An unclaimed MAC that
//   HTTP-boots gets the generic netboot.xyz menu, never a hosted installer —
//   the claim is the binding that turns "a machine booted" into "this device
//   booted" (ADR-003 §3).
// * The MAC itself lives as a generic-entity attribute (the owner's decision
//   on ADR-003 open question (a) — option 3, an `entity_field_defs` "MAC
//   Address" text field). This page does not edit that attribute; it binds
//   the MAC to a device record through the claim (netboot_configs), which is
//   kernel data per ADR-002.
// * The claim + run tables (`netboot_configs` / `netboot_runs`) are slice B's
//   work and may not exist yet. The page calls the documented slice-B API
//   shape (`GET /api/v1/provision/configs`,
//   `GET /api/v1/provision/configs/{id}/runs`, `POST /api/v1/provision/claim`)
//   and, when the endpoints answer 404, says so plainly instead of
//   pretending the feature is live.
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import PageHeader from "../components/PageHeader";
import { EmptyState, LoadError, TableSkeleton } from "../components/StatusStates";
import { api } from "../api";
import type { NetbootConfig, NetbootRun } from "../api";

/**
 * The device types that can be provisioned. ADR-003's scope is the two home
 * servers plus the VMs they host (Macs are ABM/ADE — issue #24 "Out" list),
 * so only `physical_servers` and `virtual_machines` are claimable here.
 */
const DEVICE_TYPES = [
  { value: "physical_servers", label: "Physical server", resource: "physical-servers" },
  { value: "virtual_machines", label: "Virtual machine", resource: "virtual-machines" },
] as const;

type DeviceType = (typeof DEVICE_TYPES)[number]["value"];

/** Loose MAC form check — the server is the authority; this only catches typos. */
const MAC_PATTERN = /^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$/;

/** Human label for any device row, whatever its model names its fields. */
function deviceLabel(row: Record<string, unknown>): string {
  const v =
    row.theme_name ??
    row.vf_short_name ??
    row.name ??
    row.hostname ??
    row.display_name;
  return typeof v === "string" && v !== "" ? v : `#${row.id}`;
}

/**
 * One outcome chip. Colour is never the only carrier — the word is the
 * message, the tint is just emphasis. A run with no `finished_at` is still
 * in flight, whatever its outcome field says.
 */
function OutcomeChip({ run }: { run: NetbootRun }) {
  const running = run.finished_at == null;
  const label = running ? "Running" : run.outcome;
  const tint =
    running
      ? "bg-warning-subtle text-text"
      : run.outcome === "failed"
        ? "bg-error-subtle text-error-text"
        : run.outcome === "claimed"
          ? "bg-info-subtle text-info"
          : "bg-success-subtle text-text"; // installed | semaphore_ok | anything else positive
  return (
    <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${tint}`}>
      {label}
    </span>
  );
}

/** One "step — status" pair of a run's step list. */
function StepChip({ name, status }: { name: string; status: string }) {
  const tint =
    status === "failed"
      ? "bg-error-subtle text-error-text"
      : status === "pending" || status === "running"
        ? "bg-warning-subtle text-text"
        : "bg-success-subtle text-text";
  return (
    <span className={`px-2 py-0.5 rounded text-xs ${tint}`}>
      {name}: {status}
    </span>
  );
}

function fmtDate(v: string | null | undefined): string {
  if (!v) return "—";
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString();
}

export default function Provisioning() {
  const qc = useQueryClient();
  const [deviceType, setDeviceType] = useState<DeviceType>("physical_servers");
  const [deviceId, setDeviceId] = useState("");
  const [mac, setMac] = useState("");
  const [osProfile, setOsProfile] = useState("");
  const [claimedNote, setClaimedNote] = useState<string | null>(null);
  const [selectedConfigId, setSelectedConfigId] = useState<number | null>(null);

  // --- The claim flow's device picker (typed asset tables, existing API) ---
  const typeMeta = DEVICE_TYPES.find((t) => t.value === deviceType)!;
  const devices = useQuery({
    queryKey: ["provision", "device-options", typeMeta.resource],
    queryFn: () => api.list(typeMeta.resource),
  });
  const deviceOptions = useMemo(
    () =>
      (devices.data ?? [])
        .map((r) => ({ id: Number(r.id), label: deviceLabel(r) }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    [devices.data]
  );

  // --- Claims (slice B: netboot_configs via GET /provision/configs) ---
  const configs = useQuery({
    queryKey: ["provision", "configs"],
    queryFn: () => api.provisionConfigs(),
  });
  const configRows = configs.data ?? [];
  const isUnavailable = (e: unknown) =>
    e instanceof Error && /^404\b/.test(e.message);

  // --- Run history (slice B: netboot_runs via GET /provision/configs/{id}/runs) ---
  const config = useMemo(
    () =>
      configRows.find((c) => c.id === selectedConfigId) ??
      (selectedConfigId == null ? configRows[0] : undefined),
    [configRows, selectedConfigId]
  );
  const runs = useQuery({
    queryKey: ["provision", "runs", config?.id],
    queryFn: () => api.provisionRuns(config!.id),
    enabled: config != null,
  });

  // --- The claim mutation (POST /provision/claim) ---
  const macValid = MAC_PATTERN.test(mac.trim());
  const claim = useMutation({
    mutationFn: () =>
      api.provisionClaim({
        device_type: deviceType,
        device_id: Number(deviceId),
        claimed_mac: mac.trim(),
        os_profile: osProfile.trim() || null,
      }),
    onSuccess: (_res) => {
      const label =
        deviceOptions.find((d) => String(d.id) === deviceId)?.label ??
        `#${deviceId}`;
      setClaimedNote(
        `Claimed ${mac.trim()} for ${label} — the boot server will now render this device's menu instead of the generic netboot.xyz one.`
      );
      setMac("");
      setOsProfile("");
      qc.invalidateQueries({ queryKey: ["provision", "configs"] });
    },
    onError: () => setClaimedNote(null),
  });

  const canSubmit = deviceId !== "" && macValid && !claim.isPending;
  const claimError = claim.error as Error | null;

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title="Provisioning"
        subtitle="Unattended UEFI HTTP Boot for the home servers and their VMs (ADR-003). Nothing boots unattended until a MAC is claimed."
      />

      <p className="text-sm text-text-secondary mb-4">
        A machine on the wire identifies itself only by its NIC MAC. Every
        <span className="font-medium"> unclaimed MAC gets the generic netboot.xyz menu</span>{" "}
        — never a hosted installer — so no device reaches its installer until
        someone claims the MAC below. The MAC itself lives as a generic-entity
        attribute (“MAC Address” text field on the entity type); the claim
        recorded here is the kernel binding (`netboot_configs`) the boot server
        resolves. Claim + run history are recorded server-side; the tables are
        slice B's, so if the provisioning API is not deployed yet this page says
        so instead of showing invented data.
      </p>

      {/* ---------------- Claim flow ---------------- */}
      <section aria-labelledby="claim-heading" className="mb-8">
        <h2 id="claim-heading" className="text-lg font-semibold mb-2">
          Claim a MAC
        </h2>
        <p className="text-sm text-text-secondary mb-3">
          Pick the device, paste the MAC that showed up in the boot server's
          log, and claim it. Once claimed, the menu served to that MAC is
          rendered from the device record.
        </p>

        <form
          className="flex flex-wrap items-end gap-3 max-w-4xl"
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) claim.mutate();
          }}
        >
          <div className="flex flex-col gap-1">
            <label htmlFor="provision-device-type" className="text-sm font-medium">
              Device type
            </label>
            <select
              id="provision-device-type"
              value={deviceType}
              onChange={(e) => {
                setDeviceType(e.target.value as DeviceType);
                setDeviceId("");
              }}
              className="px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              {DEVICE_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="provision-device" className="text-sm font-medium">
              Device
            </label>
            <select
              id="provision-device"
              value={deviceId}
              onChange={(e) => setDeviceId(e.target.value)}
              aria-describedby="provision-device-help"
              className="px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm min-w-56 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              <option value="" disabled>
                {devices.isLoading
                  ? "Loading devices…"
                  : deviceOptions.length === 0
                    ? "No devices of this type"
                    : "Select a device…"}
              </option>
              {deviceOptions.map((d) => (
                <option key={d.id} value={String(d.id)}>
                  {d.label}
                </option>
              ))}
            </select>
            <span id="provision-device-help" className="text-xs text-text-muted">
              The device record the boot menu is rendered from.
            </span>
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="provision-mac" className="text-sm font-medium">
              MAC address
            </label>
            <input
              id="provision-mac"
              type="text"
              value={mac}
              onChange={(e) => setMac(e.target.value)}
              placeholder="00:11:22:33:44:55"
              autoComplete="off"
              aria-required="true"
              aria-invalid={mac.trim() !== "" && !macValid}
              aria-describedby={mac.trim() !== "" && !macValid ? "provision-mac-error" : "provision-mac-help"}
              className={`px-3 py-1.5 border bg-surface text-text rounded-md text-sm w-56 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
                mac.trim() !== "" && !macValid ? "border-error" : "border-border"
              }`}
            />
            {mac.trim() !== "" && !macValid ? (
              <span id="provision-mac-error" role="alert" className="text-xs text-error-text">
                Not a MAC address — six hex pairs, e.g. 00:11:22:33:44:55.
              </span>
            ) : (
              <span id="provision-mac-help" className="text-xs text-text-muted">
                As it appears in the boot server's request log.
              </span>
            )}
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="provision-os-profile" className="text-sm font-medium">
              OS profile (optional)
            </label>
            <input
              id="provision-os-profile"
              type="text"
              value={osProfile}
              onChange={(e) => setOsProfile(e.target.value)}
              placeholder="e.g. ubuntu-24.04"
              className="px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm w-56 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            />
            <span className="text-xs text-text-muted">
              Left empty, the menu is rendered from the device's OS fields.
            </span>
          </div>

          <button
            type="submit"
            disabled={!canSubmit}
            className="px-3 py-1.5 bg-primary-600 text-white rounded-md text-sm font-medium hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {claim.isPending ? "Claiming…" : "Claim MAC"}
          </button>
        </form>

        {claimError && (
          <div role="alert" className="mt-3 max-w-4xl">
            <LoadError
              what="the claim"
              message={claimError.message}
              onRetry={() => claim.reset()}
            />
          </div>
        )}
        {claimedNote && (
          <p
            role="status"
            className="mt-3 max-w-4xl rounded-md border border-success bg-success-subtle px-3 py-2 text-sm text-text"
          >
            {claimedNote}
          </p>
        )}
      </section>

      {/* ---------------- Claimed MACs ---------------- */}
      <section aria-labelledby="claims-heading" className="mb-8">
        <h2 id="claims-heading" className="text-lg font-semibold mb-2">
          Claimed MACs
        </h2>
        {configs.isLoading && (
          <TableSkeleton label="Loading claimed MACs" rows={4} columns={5} />
        )}
        {configs.isError &&
          (isUnavailable(configs.error) ? (
            <EmptyState
              title="The provisioning API isn't deployed yet"
              description="Slice B's claim and run tables (netboot_configs / netboot_runs) are not served by this backend — GET /api/v1/provision/configs answered 404. This page shows no claims rather than invented ones; nothing boots unattended either way."
            />
          ) : (
            <LoadError
              what="claimed MACs"
              message={(configs.error as Error)?.message}
              onRetry={() => configs.refetch()}
            />
          ))}
        {!configs.isLoading && !configs.isError && configRows.length === 0 && (
          <EmptyState
            title="No MACs claimed yet"
            description="Claim one above — until then every network-booting machine lands on the generic netboot.xyz menu."
          />
        )}
        {!configs.isLoading && !configs.isError && configRows.length > 0 && (
          <div className="max-w-5xl overflow-x-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <caption className="sr-only">
                Claimed MACs and the devices they boot
              </caption>
              <thead>
                <tr className="border-b border-border text-left">
                  <th scope="col" className="px-3 py-2 font-medium">Device</th>
                  <th scope="col" className="px-3 py-2 font-medium">MAC</th>
                  <th scope="col" className="px-3 py-2 font-medium">OS profile</th>
                  <th scope="col" className="px-3 py-2 font-medium">Claimed at</th>
                  <th scope="col" className="px-3 py-2 font-medium">Enabled</th>
                </tr>
              </thead>
              <tbody>
                {configRows.map((c) => (
                  <tr key={c.id} className="border-b border-border last:border-b-0">
                    <td className="px-3 py-2">{c.device_label ?? `${c.device_type} #${c.device_id}`}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{c.claimed_mac}</td>
                    <td className="px-3 py-2">{c.os_profile ?? "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{fmtDate(c.claimed_at)}</td>
                    <td className="px-3 py-2">{c.enabled ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ---------------- Run history ---------------- */}
      <section aria-labelledby="runs-heading" className="mb-8">
        <h2 id="runs-heading" className="text-lg font-semibold mb-2">
          Run history
        </h2>
        {configRows.length > 0 && (
          <div className="flex flex-col gap-1 mb-3 max-w-xs">
            <label htmlFor="provision-run-device" className="text-sm font-medium">
              Device
            </label>
            <select
              id="provision-run-device"
              value={config?.id ?? ""}
              onChange={(e) => setSelectedConfigId(Number(e.target.value))}
              className="px-3 py-1.5 border border-border bg-surface text-text rounded-md text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
            >
              {configRows.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.device_label ?? `${c.device_type} #${c.device_id}`} ({c.claimed_mac})
                </option>
              ))}
            </select>
          </div>
        )}
        {config && (
          <>
            {runs.isLoading && (
              <TableSkeleton label="Loading provisioning runs" rows={4} columns={4} />
            )}
            {runs.isError &&
              (isUnavailable(runs.error) ? (
                <EmptyState
                  title="Run history isn't available yet"
                  description="GET /api/v1/provision/configs/{id}/runs answered 404 — slice B's run recording is not deployed, so there is no history to show for this device."
                />
              ) : (
                <LoadError
                  what="provisioning runs"
                  message={(runs.error as Error)?.message}
                  onRetry={() => runs.refetch()}
                />
              ))}
            {!runs.isLoading && !runs.isError && (runs.data ?? []).length === 0 && (
              <EmptyState
                title="No provisioning runs recorded yet"
                description="This MAC has no recorded boots. Power-cycle the machine over HTTP Boot and its run will appear here."
              />
            )}
            {!runs.isLoading && !runs.isError && (runs.data ?? []).length > 0 && (
              <div className="max-w-5xl overflow-x-auto rounded-md border border-border">
                <table className="w-full text-sm">
                  <caption className="sr-only">
                    Provisioning runs for the selected device, each with its steps
                  </caption>
                  <thead>
                    <tr className="border-b border-border text-left">
                      <th scope="col" className="px-3 py-2 font-medium">Started</th>
                      <th scope="col" className="px-3 py-2 font-medium">Finished</th>
                      <th scope="col" className="px-3 py-2 font-medium">Outcome</th>
                      <th scope="col" className="px-3 py-2 font-medium">Steps</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(runs.data ?? []).map((r) => (
                      <tr key={r.id} className="border-b border-border last:border-b-0 align-top">
                        <td className="px-3 py-2 whitespace-nowrap">{fmtDate(r.started_at)}</td>
                        <td className="px-3 py-2 whitespace-nowrap">{fmtDate(r.finished_at)}</td>
                        <td className="px-3 py-2">
                          <OutcomeChip run={r} />
                        </td>
                        <td className="px-3 py-2">
                          {(r.steps ?? []).length === 0 ? (
                            <span className="text-xs text-text-muted">No steps recorded</span>
                          ) : (
                            <div className="flex flex-wrap gap-1.5">
                              {r.steps!.map((s, i) => (
                                <StepChip key={`${r.id}-${i}`} name={s.name} status={s.status} />
                              ))}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
        {configRows.length === 0 && !configs.isLoading && !configs.isError && (
          <p className="text-sm text-text-secondary">
            Run history is per device, keyed to its claim — claim a MAC first and
            its runs will be listed here.
          </p>
        )}
      </section>
    </div>
  );
}
