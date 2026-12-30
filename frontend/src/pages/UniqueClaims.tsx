// Issue #60 — UI surface for the ADR-002 kernel resource `unique_claims`
// (ADR-002 §3): uniqueness over JSONB without DDL. The CRUD layer normally
// maintains claims itself (create → active claim, update → re-claim, delete →
// retired), but operators need to inspect them, retire a value by hand and
// see what a domain still holds. Retired rows stay indexed on purpose — a
// retired name is never reused (ADR-001 §6).
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import { useLookups, textCol, roCol, selectCol, numCol, fkCol } from "../lib/columns";
import { api } from "../api";

const RESOURCE = "unique-claims";

const STATUS_VALUES = ["active", "retired"];

const REQUIRED_FIELDS: RequiredField[] = [
  { field: "entity_type", label: "Entity Type" },
  { field: "entity_id", label: "Entity ID" },
  { field: "field_key", label: "Field Key" },
  { field: "value", label: "Value", hint: "Values are unique per (entity type, field key, domain)." },
  { field: "status", label: "Status" },
];

export default function UniqueClaims() {
  const { map } = useLookups(["domains"]);
  // Shared with EntityGrid's own query (same key) — one fetch backs both.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("entity_type", "Entity Type", 160),
      numCol("entity_id", "Entity ID"),
      textCol("field_key", "Field Key", 140),
      textCol("value", "Value", 220),
      fkCol("domain_id", "Domain", map.domains ?? []),
      selectCol("status", "Status", [...STATUS_VALUES]),
      roCol("created_at", "Created At", 180),
    ],
    [map.domains]
  );

  const empty = (rows?.length ?? 0) === 0;

  return (
    <EntityGrid
      resource={RESOURCE}
      title="Unique Claims"
      description="Uniqueness over JSONB without DDL (ADR-002): the (entity type, field key, value, domain) tuples that reserve a name. Retired claims are kept on purpose — a retired name is never reused. Domain blank means the claim is global."
      columns={columns}
      newRowDefaults={{
        entity_type: "generic-entities",
        entity_id: 1,
        field_key: "short_name",
        value: `new-claim-${Math.random().toString(36).slice(2, 6)}`,
        status: "active",
      }}
      requiredFields={REQUIRED_FIELDS}
      panel={
        empty ? (
          <EmptyState
            title="No unique claims recorded yet"
            description="Claims are usually written automatically when a record with a unique_scope field is created. Add one with “+ Add row” to reserve a value by hand."
          />
        ) : undefined
      }
    />
  );
}
