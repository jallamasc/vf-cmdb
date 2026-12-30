import { useCallback, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import PhotoField from "../components/PhotoField";
import CredentialField from "../components/CredentialField";
import AutomationTab from "../components/AutomationTab";
import { StencilRow } from "../components/StencilField";
import { api, Row } from "../api";
import { useLookups, roCol } from "../lib/columns";
import { genericFieldCol } from "../lib/genericColumns";
import { CAPABILITY_LABELS } from "../lib/capabilities";
import type { StorageKind } from "../lib/fieldTypes";

/**
 * Issue #28 part C — the record grid stays, but the page now also makes the
 * *model* legible before you hit it: a compact strip stating what the type
 * enables (capability chips) and, behind a disclosure, what each custom
 * field is (label, key, backing type, required). Editing stays in the Entity
 * Type Builder — this is a read-only view of the definition, not a form dump.
 */

/** Page-level skeleton that matches the strip + grid layout that replaces it. */
function ViewSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading records" className="space-y-3 py-2">
      <div className="h-20 rounded-lg border border-border bg-surface p-3 space-y-2">
        <div className="h-3.5 w-56 rounded bg-neutral-200" />
        <div className="h-3.5 w-80 rounded bg-neutral-100" />
      </div>
      <div className="rounded border border-border overflow-hidden">
        <div className="h-10 bg-neutral-100 border-b border-border" />
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="flex gap-3 px-3 py-3 border-b border-border last:border-b-0">
            <span className="h-3.5 w-12 rounded bg-neutral-100" />
            <span className="h-3.5 w-40 rounded bg-neutral-200" />
            <span className="h-3.5 flex-1 rounded bg-neutral-100" style={{ opacity: 1 - i * 0.1 }} />
          </div>
        ))}
      </div>
      <p className="sr-only">Loading records…</p>
    </div>
  );
}

/** Read-only summary of the type's model: capabilities + custom fields. */
function TypeModelStrip({
  entityType,
  fieldDefs,
  fieldTypeNameById,
}: {
  entityType: Row;
  fieldDefs: Row[];
  fieldTypeNameById: Map<number, { label: string; storageKind: StorageKind }>;
}) {
  const capabilities: string[] = Array.isArray(entityType.capabilities)
    ? entityType.capabilities
    : [];
  return (
    <section
      aria-label={`What the “${entityType.label}” type defines`}
      className="mb-3 rounded-lg border border-border bg-surface p-3"
    >
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-sm font-medium">This type records:</span>
        {capabilities.length === 0 ? (
          <span className="text-sm text-text-muted italic">no extra capabilities enabled</span>
        ) : (
          capabilities.map((c) => (
            <span
              key={c}
              className="px-2 py-0.5 rounded-full bg-info-subtle text-xs text-neutral-800"
            >
              {CAPABILITY_LABELS[c as keyof typeof CAPABILITY_LABELS] ?? c}
            </span>
          ))
        )}
        <span className="text-xs text-text-muted">
          Manage the definition in the{" "}
          <Link
            to="/entity-types"
            className="underline underline-offset-2 text-primary-700 hover:text-primary-800"
          >
            Entity Type Builder
          </Link>
          .
        </span>
      </div>
      {fieldDefs.length > 0 && (
        <details className="mt-2">
          <summary className="text-sm cursor-pointer select-none hover:text-text font-medium">
            Field definitions ({fieldDefs.length})
          </summary>
          <table className="mt-2 w-full text-sm">
            <caption className="sr-only">
              Custom fields on this type: what each one is and where the value
              is stored.
            </caption>
            <thead>
              <tr className="text-left text-xs text-text-secondary border-b border-border">
                <th scope="col" className="py-1 pr-3 font-medium">Field</th>
                <th scope="col" className="py-1 pr-3 font-medium">Stored as</th>
                <th scope="col" className="py-1 pr-3 font-medium">Backed by</th>
                <th scope="col" className="py-1 font-medium">Required</th>
              </tr>
            </thead>
            <tbody>
              {fieldDefs.map((f) => {
                const ft = fieldTypeNameById.get(f.field_type_id as number);
                return (
                  <tr key={f.id} className="border-b border-border last:border-b-0">
                    <td className="py-1 pr-3">
                      {String(f.label ?? f.key)}
                      {f.required ? (
                        <span className="text-text-muted ml-1 text-xs">(required)</span>
                      ) : null}
                    </td>
                    <td className="py-1 pr-3 font-mono text-xs text-text-secondary">
                      attributes.{String(f.key)}
                    </td>
                    <td className="py-1 pr-3">
                      {ft ? ft.label : "—"}
                      {ft && (
                        <span className="text-text-muted ml-1 text-xs">({ft.storageKind})</span>
                      )}
                      {f.reference_target_type ? (
                        <span className="text-text-muted ml-1 text-xs">
                          → {String(f.reference_target_type)}
                        </span>
                      ) : null}
                    </td>
                    <td className="py-1">{f.required ? "Yes" : "No"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </details>
      )}
    </section>
  );
}

/**
 * Phase 5 Task 22 (Req 18.1/18.2) — the row-selection-driven detail area for
 * whichever capabilities the entity type actually enables. Nothing renders
 * for a type with neither `photo` nor `stencil_diagram` enabled. `PhotoField`
 * is new (Task 22); the stencil/anchor half reuses `StencilField.tsx`'s
 * `StencilRow` — a single-record stencil+anchor editor — completely as-is.
 *
 * Phase 5 Task 32 (Req 26.2) — also shows the selected record's linked usage
 * / management IP when the type has the ip_assignment Capability. Read-only:
 * both are already required (and thus already linked) on every record with
 * this capability by the time it can be selected here — see
 * `CreateWithIpForm` below for how a brand-new record links them.
 */
function CapabilityPanel({
  entityType,
  selected,
}: {
  entityType: Row;
  selected: Row | null;
}) {
  const qc = useQueryClient();
  const capabilities: string[] = Array.isArray(entityType.capabilities)
    ? entityType.capabilities
    : [];
  const hasPhoto = capabilities.includes("photo");
  const hasStencil = capabilities.includes("stencil_diagram");
  const hasIpAssignment = capabilities.includes("ip_assignment");
  const hasCredential = capabilities.includes("ansible_managed");
  // Task 39 (Req 31.1) — the automation tab shares its capability gate with
  // the credential section: both are meaningful only once ansible_managed
  // is on (a device needs a credential AND a Semaphore inventory to be
  // "Ansible-managed" in this app's sense).
  const hasAutomation = capabilities.includes("ansible_managed");

  const { data: usageIp } = useQuery({
    queryKey: ["ip-assignments", selected?.ip_id],
    queryFn: () => api.get("ip-assignments", selected!.ip_id),
    enabled: hasIpAssignment && selected?.ip_id != null,
  });
  const { data: managementIp } = useQuery({
    queryKey: ["ip-assignments", selected?.management_ip_id],
    queryFn: () => api.get("ip-assignments", selected!.management_ip_id),
    enabled: hasIpAssignment && selected?.management_ip_id != null,
  });

  if (!hasPhoto && !hasStencil && !hasIpAssignment && !hasCredential && !hasAutomation)
    return null;

  if (!selected) {
    return (
      <div
        role="note"
        className="mb-3 px-3 py-2 border border-dashed border-border rounded text-sm text-text-muted bg-surface"
      >
        Select a row to manage its{" "}
        {[
          hasPhoto && "photo",
          hasStencil && "stencil",
          hasIpAssignment && "IP assignment",
          hasCredential && "credential",
          hasAutomation && "automation",
        ]
          .filter(Boolean)
          .join(" / ")}
        .
      </div>
    );
  }

  const addressOf = (ip: Row | undefined) =>
    ip?.ipv4_address || ip?.ipv6_address || (ip ? `#${ip.id}` : "—");

  const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div>
      <p className="text-xs font-medium text-text-secondary mb-1">{title}</p>
      {children}
    </div>
  );

  return (
    <div className="mb-3 px-3 py-2.5 border border-border bg-surface-raised rounded space-y-2.5">
      {hasPhoto && (
        <Section title="Photo">
          <PhotoField resource="generic-entities" row={selected} />
        </Section>
      )}
      {hasStencil && (
        <Section title="Stencil diagram">
          <StencilRow
            resource="generic-entities"
            row={selected}
            onChanged={() => qc.invalidateQueries({ queryKey: ["generic-entities"] })}
          />
        </Section>
      )}
      {hasIpAssignment && (
        <Section title="IP assignment">
          <p className="text-sm text-text-secondary">
            Usage: <span className="font-mono text-text">{addressOf(usageIp)}</span>
            {"  ·  "}
            Management: <span className="font-mono text-text">{addressOf(managementIp)}</span>
          </p>
        </Section>
      )}
      {hasCredential && (
        <Section title="Default admin credential">
          <CredentialField resource="generic-entities" row={selected} />
        </Section>
      )}
      {hasAutomation && (
        <Section title="Automation">
          <AutomationTab resource="generic-entities" row={selected} />
        </Section>
      )}
    </div>
  );
}

/**
 * Phase 5 Task 32 (Req 26.1) — a Generic_Entity whose Entity_Type_Def has the
 * ip_assignment Capability must be created with BOTH a usage IP and a
 * management IP already linked; `crud._validate_generic_entity_ip_assignment`
 * rejects a create/update missing either once the capability is on.
 * `EntityGrid`'s own "+ Add row" (a single synchronous defaults object,
 * POSTed immediately) can't supply that — the two IpAssignment rows have to
 * exist first — so for this capability it's replaced with this small guided
 * form: create the usage IP, the management IP, then the record referencing
 * both, then point each IpAssignment's `assigned_to_type`/`assigned_to_id`
 * back at the new record (the same polymorphic linkage every other
 * `ip_assignments` row uses, e.g. `DeviceDashboard.tsx`'s IpAssignmentsTab).
 */
function CreateWithIpForm({ entityType }: { entityType: Row }) {
  const qc = useQueryClient();
  const [usageIp, setUsageIp] = useState("");
  const [managementIp, setManagementIp] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [statusIsError, setStatusIsError] = useState(false);

  const create = useMutation({
    mutationFn: async () => {
      const usage = await api.create("ip-assignments", {
        ipv4_address: usageIp.trim(),
        status: "active",
        is_primary: true,
      });
      const management = await api.create("ip-assignments", {
        ipv4_address: managementIp.trim(),
        status: "active",
        is_primary: false,
      });
      const entity = await api.create("generic-entities", {
        entity_type_id: entityType.id,
        attributes: {},
        ip_id: usage.id,
        management_ip_id: management.id,
      });
      await Promise.all([
        api.update("ip-assignments", usage.id, {
          assigned_to_type: "generic-entities",
          assigned_to_id: entity.id,
        }),
        api.update("ip-assignments", management.id, {
          assigned_to_type: "generic-entities",
          assigned_to_id: entity.id,
        }),
      ]);
      return entity;
    },
    onSuccess: () => {
      setStatus("Created — the new record is in the grid below.");
      setStatusIsError(false);
      setUsageIp("");
      setManagementIp("");
      qc.invalidateQueries({ queryKey: ["generic-entities"] });
    },
    onError: (e: unknown) => {
      setStatus(
        e instanceof Error
          ? `Create failed: ${e.message}`
          : "Create failed — no record was written."
      );
      setStatusIsError(true);
    },
  });

  return (
    <div className="mb-3 px-3 py-2.5 border border-border bg-surface-raised rounded space-y-2">
      <p className="text-sm font-medium">
        Create a record — usage + management IP required
      </p>
      <div className="flex items-end gap-2 flex-wrap">
        <div className="flex-1 min-w-[10rem]">
          <label htmlFor="new-usage-ip" className="block text-xs font-medium text-text-secondary mb-0.5">
            Usage IP
          </label>
          <input
            id="new-usage-ip"
            value={usageIp}
            onChange={(e) => setUsageIp(e.target.value)}
            placeholder="Usage IP, e.g. 10.0.0.5"
            className="w-full border border-border rounded px-2 py-1 text-sm bg-surface"
          />
        </div>
        <div className="flex-1 min-w-[10rem]">
          <label htmlFor="new-management-ip" className="block text-xs font-medium text-text-secondary mb-0.5">
            Management IP
          </label>
          <input
            id="new-management-ip"
            value={managementIp}
            onChange={(e) => setManagementIp(e.target.value)}
            placeholder="Management IP, e.g. 10.0.1.5"
            className="w-full border border-border rounded px-2 py-1 text-sm bg-surface"
          />
        </div>
        <button
          type="button"
          onClick={() => create.mutate()}
          disabled={create.isPending || !usageIp.trim() || !managementIp.trim()}
          className="px-2.5 py-1.5 text-sm rounded bg-primary-600 text-white hover:bg-primary-700 disabled:opacity-50"
        >
          {create.isPending ? "Creating…" : "Create record"}
        </button>
      </div>
      <p className="text-xs text-text-muted">
        Both IPs are created first, linked to the new record, and shown in the
        panel below once you select its row.
      </p>
      {status && (
        <p
          role={statusIsError ? "alert" : "status"}
          aria-live="polite"
          className={`text-xs ${statusIsError ? "text-error-text font-medium" : "text-text-secondary"}`}
        >
          {status}
        </p>
      )}
    </div>
  );
}

/**
 * Phase 5 Task 20 — operator-facing CRUD over one Entity_Type_Def's
 * Generic_Entity records (Req 16). Reached via `/entities/:typeSlug` (a link
 * per row in `EntityTypeBuilder`'s grid). Columns are derived entirely from
 * the type's Entity_Field_Defs (Req 16.1); every change persists through
 * `EntityGrid`'s normal CRUD path over the `generic-entities` resource
 * (Req 16.2) — see `lib/genericColumns.tsx` for how each field's column/
 * editor is picked from its storage kind.
 */
export default function GenericEntityView() {
  const { typeSlug } = useParams<{ typeSlug: string }>();
  const [selected, setSelected] = useState<Row | null>(null);
  const handleSelection = useCallback(
    (rows: Row[]) => setSelected(rows.length === 1 ? rows[0] : null),
    []
  );

  const {
    data: entityTypes,
    isLoading: typesLoading,
    isError: typesError,
    refetch: refetchTypes,
  } = useQuery({
    queryKey: ["entity-type-defs"],
    queryFn: () => api.list("entity-type-defs"),
  });
  const entityType = (entityTypes ?? []).find((t) => t.slug === typeSlug) ?? null;

  const { data: allFieldDefs, isLoading: fieldsLoading } = useQuery({
    queryKey: ["entity-field-defs"],
    queryFn: () => api.list("entity-field-defs"),
  });
  const fieldDefs = useMemo(
    () =>
      (allFieldDefs ?? [])
        .filter((f) => f.entity_type_id === entityType?.id)
        .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0)),
    [allFieldDefs, entityType?.id]
  );

  const { map: fieldTypeMap, isLoading: fieldTypesLoading } = useLookups([
    "field-type-defs",
  ]);
  const fieldTypeById = useMemo(() => {
    const m = new Map<number, { label: string; storageKind: StorageKind }>();
    (fieldTypeMap["field-type-defs"] ?? []).forEach((ft) =>
      m.set(ft.id, { label: String(ft.label ?? ft.slug ?? ""), storageKind: ft.storage_kind })
    );
    return m;
  }, [fieldTypeMap]);
  const storageKindByFieldTypeId = useMemo(() => {
    const m = new Map<number, StorageKind>();
    (fieldTypeMap["field-type-defs"] ?? []).forEach((ft) =>
      m.set(ft.id, ft.storage_kind)
    );
    return m;
  }, [fieldTypeMap]);

  // Reference-typed fields each need their own dropdown options, loaded from
  // whichever resource their `reference_target_type` names (which resource
  // that is varies per field, unlike the app's other lookup sets).
  const referenceSlugs = useMemo(
    () =>
      Array.from(
        new Set(
          fieldDefs
            .filter((f) => storageKindByFieldTypeId.get(f.field_type_id) === "reference")
            .map((f) => f.reference_target_type as string | null)
            .filter((s): s is string => !!s)
        )
      ),
    [fieldDefs, storageKindByFieldTypeId]
  );
  const { map: referenceMap, isLoading: referenceLoading } = useLookups(referenceSlugs);

  const columns = useMemo(
    () => [
      roCol("id", "ID", 60),
      ...fieldDefs.map((f) =>
        genericFieldCol(
          f,
          storageKindByFieldTypeId.get(f.field_type_id),
          f.reference_target_type ? referenceMap[f.reference_target_type as string] ?? [] : []
        )
      ),
    ],
    [fieldDefs, storageKindByFieldTypeId, referenceMap]
  );

  if (typesLoading) {
    return <ViewSkeleton />;
  }
  if (typesError) {
    return (
      <div
        role="alert"
        className="px-4 py-3 rounded-lg border border-error bg-error-subtle text-sm text-text flex items-center justify-between gap-3"
      >
        <span>Couldn't load the entity types, so this page can't tell which type “{typeSlug}” is.</span>
        <button
          type="button"
          onClick={() => refetchTypes()}
          className="shrink-0 px-2.5 py-1 rounded border border-border bg-surface hover:bg-surface-raised"
        >
          Try again
        </button>
      </div>
    );
  }
  if (!entityType) {
    return (
      <div
        role="alert"
        className="px-4 py-3 rounded-lg border border-error bg-error-subtle text-sm text-text"
      >
        <p className="font-medium">No Entity Type found for “{typeSlug}”.</p>
        <p className="mt-1">
          It may have been deleted or renamed — check the{" "}
          <Link to="/entity-types" className="underline underline-offset-2">
            Entity Type Builder
          </Link>
          .
        </p>
      </div>
    );
  }
  if (fieldsLoading || fieldTypesLoading || referenceLoading) {
    return <ViewSkeleton />;
  }

  // Phase 5 Task 32 (Req 26.1) — a bare "+ Add row" can't satisfy the
  // ip_assignment Capability's requirement that both IPs are linked from
  // the start, so it's hidden in favor of `CreateWithIpForm` above the grid.
  const hasIpAssignment = Array.isArray(entityType.capabilities)
    ? entityType.capabilities.includes("ip_assignment")
    : false;

  return (
    <>
      <TypeModelStrip
        entityType={entityType}
        fieldDefs={fieldDefs}
        fieldTypeNameById={fieldTypeById}
      />
      {hasIpAssignment && <CreateWithIpForm entityType={entityType} />}
      <EntityGrid
        key={entityType.id}
        resource="generic-entities"
        title={entityType.label}
        description={
          fieldDefs.length > 0
            ? `Records of the “${entityType.label}” custom asset type. Fields marked * are meant to be required; columns are managed in the Entity Type Builder.`
            : `Records of the “${entityType.label}” custom asset type. It has no custom fields yet — add some in the Entity Type Builder.`
        }
        columns={columns}
        newRowDefaults={(): Row => ({ entity_type_id: entityType.id, attributes: {} })}
        allowAdd={!hasIpAssignment}
        externalFilter={(row) => row.entity_type_id === entityType.id}
        panel={<CapabilityPanel entityType={entityType} selected={selected} />}
        onSelectionChanged={handleSelection}
      />
    </>
  );
}
