// Issue #78 — the curated brand list finally gets a management surface. The
// schema is honest about what it offers, so the copy below is too:
//
// * `Brand` is a `LookupMixin` row (full_name, abbreviation, max_length,
//   description, case_enforcement, trim_mode) plus an optional `icon` column.
//   There is NO curated-vs-seed-derived marker in the table — no source,
//   origin or provenance column — so this page cannot badge entries and says
//   so in plain words instead of implying a distinction it cannot show.
// * There is NO retirement-shaped field either (no active/retired/status
//   column, unlike `unique-claims`). Retiring a brand is therefore a plain
//   delete through the generic endpoint — always changelog-logged. The
//   backend has no IntegrityError handler on that path, so deleting a brand
//   still referenced by a device's brand_id fails at commit with a bare 500
//   ("Internal Server Error" in the grid's toast) — the page copy says so
//   instead of promising an actionable error the API does not give.
// * The list is seed-time only: `seed.py` upserts the curated list on every
//   re-seed, and there is no brand "sync now" endpoint (the one sync endpoint
//   in the backend, `/os-data/sync`, is OS families/versions, not brands).
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import EntityGrid from "../components/EntityGrid";
import type { RequiredField } from "../components/EntityGrid";
import { EmptyState } from "../components/StatusStates";
import { textCol, roCol, selectCol, iconCol } from "../lib/columns";
import { api } from "../api";

const RESOURCE = "brands";

const REQUIRED_FIELDS: RequiredField[] = [
  // Only full_name is operator-required: abbreviation is NOT NULL but always
  // forced server-side from full_name (crud.py's `_auto_abbreviate`, the same
  // contract Naming Conventions already relies on — see Naming.tsx).
  { field: "full_name", label: "Full Name" },
];

/**
 * Defaults for a brand-new row. ``full_name`` is table-wide unique
 * (case-insensitive), so a random suffix keeps repeated "+ Add row" clicks
 * from colliding — same pattern as Naming.tsx's ``newLookupDefaults``.
 */
const newRowDefaults = () => ({
  full_name: `New brand ${Math.random().toString(36).slice(2, 6)}`,
});

export default function Brands() {
  // Shared with EntityGrid's own query (same key) — one fetch backs both.
  const { data: rows } = useQuery({
    queryKey: [RESOURCE, undefined],
    queryFn: () => api.list(RESOURCE),
  });

  const columns = useMemo(
    () => [
      roCol("id", "ID", 70),
      iconCol(),
      textCol("full_name", "Full Name", 220),
      // Read-only here for the same reason as on Naming Conventions: the
      // abbreviation is always derived server-side from Full Name.
      roCol("abbreviation", "Abbreviation", 150),
      selectCol("max_length", "Max Length", [null, 1, 2, 3, 4, 5, 6, 7, 8, 9], {
        width: 120,
      }),
      textCol("description", "Description", 300),
    ],
    []
  );

  const empty = (rows?.length ?? 0) === 0;

  return (
    <div className="flex flex-col h-full">
      <p className="text-sm text-text-secondary mb-3">
        Manufacturer brands referenced by Physical Servers, Network Devices,
        Workstations and their naming prefixes. Some rows come from the
        curated seed list and some were added by hand on this page — the
        brands table records{" "}
        <span className="font-medium">no curated-vs-seed marker</span>, so
        seeded and hand-added entries look exactly alike.{" "}
        <span className="font-medium">
          The brand list is seed-time only
        </span>{" "}
        — the seeder upserts the curated list on a re-seed and there is no
        "sync now" for brands; this page is the maintenance surface. The
        schema has no retired/active field either, so retiring a brand means
        deleting it ("Delete selected") — every delete is written to the
        changelog. A brand still referenced by a device's brand_id{" "}
        <span className="font-medium">cannot be deleted</span> — remove the
        device reference first; the backend has no handler for that case and
        the delete just fails with a bare “Internal Server Error” toast.
      </p>
      <EntityGrid
        resource={RESOURCE}
        title="Brands"
        description="The curated manufacturer-brand dictionary behind device brand_id fields and auto-naming prefixes. Full CRUD through the generic endpoints."
        columns={columns}
        newRowDefaults={newRowDefaults}
        requiredFields={REQUIRED_FIELDS}
        panel={
          empty ? (
            <EmptyState
              title="No brands recorded yet"
              description="Add one with “+ Add row” — a brand the seed data missed (or that the vendor data never covered)."
            />
          ) : undefined
        }
      />
    </div>
  );
}
