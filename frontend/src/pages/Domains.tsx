// Issue #60 — UI surface for the ADR-002 kernel resource `domains`
// (ADR-002 §3): the uniqueness and naming scope records — HQ, BR1, cloud
// regions, cloud accounts — referenced by naming rules, generic entities and
// unique claims. Reference rows are deprecated (deprecated_at + replaced_by_id),
// never deleted, so the table is served as-is through generic CRUD.
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import {
  useLookups,
  textCol,
  roCol,
  selectCol,
  fkCol,
} from "../lib/columns";
import { api } from "../api";

const RESOURCE = "domains";

const KIND_VALUES = ["premises", "cloud", "cloud_account", "onprem"];

const REQUIRED_FIELDS: RequiredField[] = [
  { field: "code", label: "Code", hint: "Codes are globally unique." },
  { field: "kind", label: "Kind" },
  { field: "label", label: "Label" },
];

export default function Domains() {
  const { map } = useLookups(["sites"]);
  // The row list is shared with EntityGrid's own query (same key, so one
  // fetch backs both) and doubles as the `replaced_by_id` picker's options.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      textCol("code", "Code", 130),
      selectCol("kind", "Kind", [...KIND_VALUES]),
      textCol("label", "Label", 200),
      textCol("region", "Region", 130),
      textCol("account_id", "Account ID", 140),
      fkCol("site_id", "Site", map.sites ?? []),
      fkCol("replaced_by_id", "Replaced By", rows ?? []),
      roCol("deprecated_at", "Deprecated At", 170),
      textCol("notes", "Notes"),
    ],
    [map.sites, rows]
  );

  const empty = (rows?.length ?? 0) === 0;

  return (
    <EntityGrid
      resource={RESOURCE}
      title="Domains"
      description="Uniqueness and naming scopes (ADR-002): premises, on-prem and cloud regions/accounts whose code travels in the FQDN. Deprecate a domain by setting Deprecated At and pointing Replaced By at its successor — reference rows are never deleted."
      columns={columns}
      newRowDefaults={{
        code: `hq-${Math.random().toString(36).slice(2, 6)}`,
        kind: "premises",
        label: "New domain",
      }}
      requiredFields={REQUIRED_FIELDS}
      panel={
        empty ? (
          <EmptyState
            title="No domains defined yet"
            description="Add the first scope with “+ Add row” — e.g. kind “premises” and the site's code. Naming rules and generic entities reference domains by this code."
          />
        ) : undefined
      }
    />
  );
}
