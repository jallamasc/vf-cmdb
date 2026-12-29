import { lazy, Suspense, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import { api, Row } from "../api";
import { roCol, fkCol, generatedCol, useLookups } from "../lib/columns";
import PageHeader from "../components/PageHeader";

const INPUT_CLASS =
  "w-full border border-border bg-surface rounded-md px-2 py-1 text-sm text-text " +
  "focus:outline-none focus:ring-2 focus:ring-primary-500/40 focus:border-primary-500 " +
  "disabled:bg-surface-raised focus-visible:outline-none";

/**
 * Bug fix (round 4) — "On the details of the regions I can't add or modify
 * the data." The Overview section used to be a plain read-only `<dl>` with
 * no way to edit anything, even though this page is meant to mirror the
 * device dashboard's editable-overview idiom (`DeviceOverviewForm.tsx`).
 * This is a lighter-weight version of that same "commit on blur" pattern —
 * Region is a flat `LookupMixin` row, not a device schema, so it doesn't
 * need that component's per-device-type machinery.
 *
 * Issue #28a — the save/saved feedback now lives in an aria-live region so
 * screen readers hear the outcome, and every colour comes from the tokens.
 */
function OverviewField({
  label,
  field,
  region,
  onSaved,
  kind = "text",
  editable = true,
  help,
}: {
  label: string;
  field: string;
  region: Row;
  onSaved: () => void;
  kind?: "text" | "number" | "textarea";
  editable?: boolean;
  help?: string;
}) {
  const [value, setValue] = useState(String(region[field] ?? ""));
  const [status, setStatus] = useState<string | null>(null);
  useEffect(() => setValue(String(region[field] ?? "")), [region, field]);

  const save = useMutation({
    mutationFn: (raw: string) => {
      const trimmed = raw.trim();
      const payload =
        kind === "number"
          ? { [field]: trimmed === "" ? null : Number(trimmed) }
          : { [field]: trimmed === "" ? null : trimmed };
      return api.update("regions", region.id as number, payload);
    },
    onSuccess: () => {
      setStatus("saved");
      onSaved();
    },
    onError: (e: unknown) => {
      setStatus(e instanceof Error ? e.message : "Save failed");
      setValue(String(region[field] ?? ""));
    },
  });

  const commit = () => {
    setStatus(null);
    const current = String(region[field] ?? "");
    if (current === value.trim()) return;
    save.mutate(value);
  };

  if (!editable) {
    return (
      <div className="flex justify-between gap-3">
        <dt className="text-text-secondary">{label}</dt>
        <dd className="text-right font-mono text-text">{String(region[field] ?? "—")}</dd>
      </div>
    );
  }

  const inputId = `region-overview-${field}`;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between">
        <label htmlFor={inputId} className="text-xs font-medium text-text-secondary">
          {label}
        </label>
        {/* Save outcome is announced politely; errors as alerts. */}
        <span aria-live="polite" className="text-[11px]">
          {status === "saved" && <span className="text-success font-medium">saved</span>}
          {status && status !== "saved" && (
            <span role="alert" className="text-error font-medium">
              {status}
            </span>
          )}
        </span>
      </div>
      {kind === "textarea" ? (
        <textarea
          id={inputId}
          className={INPUT_CLASS}
          rows={2}
          value={value}
          disabled={save.isPending}
          onChange={(e) => setValue(e.target.value)}
          onBlur={commit}
        />
      ) : (
        <input
          id={inputId}
          className={INPUT_CLASS}
          type={kind === "number" ? "number" : "text"}
          value={value}
          disabled={save.isPending}
          onChange={(e) => setValue(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            if (e.key === "Escape") setValue(String(region[field] ?? ""));
          }}
        />
      )}
      {help && <p className="text-[11px] text-text-muted">{help}</p>}
    </div>
  );
}

const RegionMap = lazy(() => import("../components/RegionMap"));

/** Skeleton mirroring this page: header, two panels, sites grid. */
function RegionSkeleton() {
  return (
    <div role="status" aria-live="polite">
      <span className="sr-only">Loading region…</span>
      <div className="mb-4 space-y-2">
        <div className="vf-skeleton h-6 w-80 max-w-full rounded-md" />
        <div className="vf-skeleton h-4 w-52 rounded-md" />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <div className="vf-skeleton rounded-lg border border-border h-72" />
        <div className="vf-skeleton rounded-lg border border-border h-72" />
      </div>
      <div className="vf-skeleton rounded-lg border border-border h-64" />
    </div>
  );
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 border border-error bg-error-subtle rounded-md px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
    >
      <p className="text-sm text-text">
        <span className="font-semibold">Could not load this region.</span>{" "}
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

/**
 * Naming-convention modifications (item 4) — a dedicated detail page for one
 * Region, reached by clicking its Full Name in the Regions grid
 * (`Naming.tsx`'s `RegionLinkCol`), mirroring the "click a name -> its own
 * detail page" idiom `deviceLinkCol` already uses for servers/VMs/network
 * devices.
 *
 * A Region has no interfaces/IPs/cables to tab through the way a device
 * does, so this is a single page: its own fields, a map centered on its own
 * marker (when it has coordinates), and the one relation that actually
 * matters here — which Sites have this Region set — reusing `EntityGrid`
 * over the real `sites` resource (via `externalFilter`) so it stays a live,
 * editable view rather than a disconnected read-only snapshot.
 */
export default function RegionDetail() {
  const { id } = useParams<{ id: string }>();
  const regionId = Number(id);
  const qc = useQueryClient();

  const { data: region, isLoading, isError, error } = useQuery({
    queryKey: ["regions", regionId],
    queryFn: () => api.get("regions", regionId),
    enabled: !Number.isNaN(regionId),
  });
  const refetchRegion = () => {
    qc.invalidateQueries({ queryKey: ["regions", regionId] });
    qc.invalidateQueries({ queryKey: ["regions"] });
  };

  const { map, isLoading: lookupsLoading } = useLookups([
    "organizations",
    "clouds",
    "campuses",
    "site-addresses",
  ]);

  if (isLoading || lookupsLoading) {
    return <RegionSkeleton />;
  }
  if (isError) {
    return (
      <div>
        <ErrorState
          message={(error as Error)?.message ?? "Unknown error"}
          onRetry={refetchRegion}
        />
        <p className="mt-3 text-sm text-text-secondary">
          Back to{" "}
          <Link
            to="/naming"
            className="text-primary-700 underline decoration-transparent hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
          >
            Naming Conventions
          </Link>
          .
        </p>
      </div>
    );
  }
  if (!region) {
    return (
      <div
        role="alert"
        className="border border-error bg-error-subtle rounded-md px-4 py-3 text-sm text-text"
      >
        <span className="font-semibold">Region #{id} not found</span>
        <span className="text-text-secondary">
          {" "}
          — it may have been deleted. Back to{" "}
        </span>
        <Link
          to="/naming"
          className="text-primary-700 underline decoration-transparent hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2"
        >
          Naming Conventions
        </Link>
        .
      </div>
    );
  }

  const hasCoordinates = typeof region.latitude === "number" && typeof region.longitude === "number";

  return (
    <div className="flex flex-col h-full">
      <nav className="text-xs text-text-muted mb-1" aria-label="Breadcrumb">
        <Link
          to="/naming"
          className="hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2 rounded"
        >
          Naming Conventions
        </Link>{" "}
        / Regions
      </nav>
      <PageHeader
        title={
          <>
            {region.theme_name ? `${region.theme_name} — ` : ""}
            {region.full_name}
          </>
        }
        subtitle={
          <>
            Abbreviation <span className="font-mono">{String(region.abbreviation ?? "—")}</span>
            {region.description ? ` — ${region.description}` : ""}
          </>
        }
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">
        <section className="border border-border rounded-lg p-4 bg-surface shadow-sm">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-text-secondary mb-2">
            Overview
          </h2>
          <div className="space-y-3">
            <OverviewField label="Full Name" field="full_name" region={region} onSaved={refetchRegion} />
            <OverviewField
              label="Fantastic Name"
              field="theme_name"
              region={region}
              onSaved={refetchRegion}
              help="An optional nickname — coexists with, never replaces, the Abbreviation."
            />
            {/* Abbreviation is forced/derived from Full Name server-side
                (see crud.py's `_auto_abbreviate`) — read-only everywhere,
                same as the Naming Conventions grid. */}
            <dl>
              <div className="flex justify-between gap-3">
                <dt className="text-xs font-medium text-text-secondary self-center">Abbreviation</dt>
                <dd className="text-right font-mono text-sm text-text">{region.abbreviation ?? "—"}</dd>
              </div>
            </dl>
            <OverviewField
              label="Max Length"
              field="max_length"
              region={region}
              onSaved={refetchRegion}
              kind="number"
              help="1-9. Rejected if the current Abbreviation no longer fits."
            />
            <OverviewField label="Latitude" field="latitude" region={region} onSaved={refetchRegion} kind="number" />
            <OverviewField label="Longitude" field="longitude" region={region} onSaved={refetchRegion} kind="number" />
            <OverviewField
              label="Description"
              field="description"
              region={region}
              onSaved={refetchRegion}
              kind="textarea"
            />
          </div>
        </section>
        <section className="border border-border rounded-lg p-2 bg-surface shadow-sm">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-text-secondary mb-2 px-2 pt-1">
            Location
          </h2>
          {hasCoordinates ? (
            <Suspense
              fallback={
                <div className="text-sm text-text-muted px-2 pb-2" role="status">
                  Loading map…
                </div>
              }
            >
              <RegionMap
                regions={[region]}
                selectedCountry={null}
                onSelectCountry={() => {}}
                focusedRegionId={region.id}
              />
            </Suspense>
          ) : (
            <p className="text-sm text-text-muted px-2 pb-2">
              No coordinates set yet — set one from the Regions grid's map in
              Naming Conventions.
            </p>
          )}
        </section>
      </div>

      <div className="flex-1 min-h-0">
        <EntityGrid
          resource="sites"
          title="Sites in this region"
          description={`Sites whose Region is set to “${region.full_name}”. Edits here save immediately, same as the Sites page.`}
          columns={[
            roCol("id", "ID", 60),
            generatedCol("simple_name", "Site Code", 140),
            fkCol("organization_id", "Organization", map["organizations"] ?? []),
            fkCol("cloud_id", "Cloud", map["clouds"] ?? []),
            fkCol("campus_id", "Campus", map["campuses"] ?? []),
            fkCol("site_address_id", "Address", map["site-addresses"] ?? []),
          ]}
          externalFilter={(row) => row.region_id === region.id}
          allowAdd={false}
          allowDelete={false}
          footerHint="Sites are added/removed from the Sites page — region membership is edited there or via this Region column."
        />
      </div>
    </div>
  );
}
