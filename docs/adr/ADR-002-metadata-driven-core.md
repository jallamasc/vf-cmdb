# ADR-002 — Metadata-driven core (kernel vs generic boundary)

- **Status:** accepted (owner-approved direction, 2026-12-18)
- **Date:** 2026-12-18
- **Scope:** vf-cmdb data model — which tables are kernel, which are generic
  records, how naming rules / label templates / uniqueness become data
- **Relates to:** ADR-001 (identifiers, administration and labeling); the
  Phase 5 generic-entity layer (`field_type_defs` → `entity_type_defs` →
  `entity_field_defs` → `generic_entities`)

## Context

The owner's requirement for the next phase is: **the core can be modified
without coding on the source.** Adding a domain, a brand, a vendor, a class
(asset type), a field, a naming rule or a label template must be a data edit
through the UI or API — not a migration, not a release.

Today vf-cmdb is three things at once, with no rule saying which is which:

1. ~40 **typed asset tables** (`network_devices`, `workstations`,
   `physical_servers`, `virtual_machines`, `containers_apps`, `patch_panels`,
   `power_devices`, `cables`, …), each with its own columns and its own
   `generate_*()` function in `app/naming.py`.
2. A **generic metadata layer** built in Phase 5: `field_type_defs`,
   `entity_type_defs` (with a `capabilities` JSONB array),
   `entity_field_defs` (key, label, required, sort_order,
   `reference_target_type`), `generic_entities` (JSONB `attributes`, GIN
   indexed) and `field_visibility_overrides`, edited from the
   `EntityTypeBuilder` and `GenericEntityView` pages.
3. **Code-owned conventions**: naming grammar lives in ~20 hard-coded
   generators in `app/naming.py` (`SHORT_NAME_MAX_LENGTH = 8`,
   `_cap_short_name`), label layouts live in the frontend/export scripts, and
   uniqueness is enforced table-by-table (or not at all — `vf_short_name` has
   no unique constraint on any device table).

The estate's real inventory (68 assets, 231 ports, 125 cables) does not map
cleanly onto the typed tables: it includes monitors, docks, KVMs, an AV
receiver, cameras, a DVR, USB hubs, a distribution panel and breakers — none
of which have (or should get) a dedicated table. Adding a table per class is
exactly the loop this ADR closes.

## Decision

### 1. Two tiers: kernel and generic

**Kernel** — schema owned by code, FK integrity guaranteed by the database,
never extended by operators. A thing belongs to the kernel only if one of
these holds:

- other kernel rows need referential integrity to it, or
- its shape *is* the physical model being administered, or
- it carries a computed invariant that must not be editable by hand.

| Kernel group | Tables |
|---|---|
| Space hierarchy | `sites`, `datacenters`, `datacenter_floors`, `rooms`, `sections`, `racks`, `rack_units` |
| Connectivity | `ports` (new, polymorphic owner), `cables` (+ FK ends and TIA-606-D record fields) |
| Power chain | `power_devices`, `power_outlets` (+ load link), `breakers` (panel + breaker schedule) — breakers in a follow-up migration |
| Identity & convention | `domains`, `unique_claims`, `naming_rules`, `label_templates` |
| Audit | `change_log` |

**Generic** — every physical asset, including every class that already has a
typed table. All 68 roster assets (switches, servers, laptops desktops,
monitors, docks, KVMs, cameras, DVR, hubs, receivers) are
`generic_entities` rows keyed by an `entity_type_defs` row; their fields are
`entity_field_defs` rows; their values are `attributes` JSONB.

### 2. Freeze the typed asset tables

- **No new columns** on `network_devices`, `workstations`,
  `physical_servers`, `virtual_machines`, `containers_apps`, `patch_panels`,
  `device_interfaces`, `patch_panel_ports`, `vlans`, `subnets_*`,
  `ip_assignments`. New fields arrive as `entity_field_defs` on a generic
  type.
- **No new typed asset tables.** A new class is an `entity_type_defs` row
  created in the Entity Type Builder.
- `app/naming.py`'s `GENERATORS` map is frozen: existing typed rows keep
  computing exactly as today; new types are named by `naming_rules` only.
- The legacy typed models stay as they are, readable and writable through
  the existing CRUD — they are not dropped in this decision. A later ADR may
  retire them once the generic import has run. This ADR only forbids adding
  to them.

Rationale: without the freeze, two parallel schemas reappear (the typed
column and the generic field def for the same fact) and "no code change"
becomes false the first time an operator needs a field nobody predicted.

### 3. New tables

**`domains`** — the uniqueness and naming scope from ADR-001 §4.

```
domains  id | code UNIQUE | kind | label | region | account_id
         | site_id FK sites (nullable) | deprecated_at | replaced_by_id FK domains
         | notes
```

`code` is the token that travels in the FQDN (`HQ`, `BR1`, `us-east-1`,
`co-cun-1`). `kind` ∈ `premises` | `cloud` | `cloud_account` | `onprem`.
Cloud domains store the provider region code verbatim; `account_id` is set
only when a second account exists (ADR-001 open question 2). Reference rows
are deprecated, never deleted (`deprecated_at`, `replaced_by_id`).

**`naming_rules`** — the naming grammar as rows.

```
naming_rules  id | entity_type | rule_kind | template | separator
              | max_length | enabled | notes
              UNIQUE(entity_type, rule_kind)
```

- `entity_type` is an `ENTITY_REGISTRY` slug for kernel/typed types
  (`"cables"`, `"racks"`) or an `entity_type_defs.slug` for generic types
  (`"dock"`, `"monitor"`).
- `rule_kind` ∈ `short_name` | `long_name` | `tia_path` | `label`.
- `template` is a token string over a **closed palette** — `{class}`,
  `{brand}`, `{seq}`, `{domain}`, `{org}`, `{cloud}`, `{region}`,
  `{campus}`, `{building}`, `{floor}`, `{section}`, `{rack}`, `{unit}`,
  `{role}`, `{os}`, `{name}`. Tokens resolve from the record and its
  reference lookups; `{seq}` is the next free sequence per
  (domain, class, brand), computed, never typed.
- Editing a rule never rewrites a name already printed:
  `label_printed = true` on an object forces `reprint_required` on rename.
- A `GET …/naming-rules/{id}/dry-run` renders the template for given token
  values without persisting.

**`label_templates`** — the label layouts from ADR-001 §11 as rows.

```
label_templates  id | media_code | object_kind | name | lines JSONB
                 | qr_field | max_lines | enabled
                 UNIQUE(media_code, object_kind)
```

`media_code` ∈ `tze-18` | `tze-fx-12` | `dymo-25x54` | `hse`;
`object_kind` ∈ `device` | `port` | `cable` | `asset`. `lines` is an ordered
JSONB array of token strings (same palette as naming rules plus `{short}`
and `{theme_name}`), one per printed line. `qr_field` names the payload
source; the QR goes only on `tze-18` and `dymo-25x54` — a 25-module symbol
does not fit 12 mm tape (ADR-001 §11).

**`unique_claims`** — uniqueness over JSONB without DDL.

```
unique_claims  id | entity_type | entity_id | field_key | value
               | domain_id FK domains (nullable = global) | status
               | created_at
               status ∈ active | retired
               UNIQUE INDEX (entity_type, field_key, value, COALESCE(domain_id, 0))
```

The index covers `retired` rows too, so a retired name is never reused
(ADR-001 §6). This is the mechanism that makes `UNIQUE(domain_id,
short_name)` — impossible to express on a JSONB `attributes` column — a
data-level constraint. The claim table is maintained by the CRUD layer
(create → active claim; update → re-claim; delete → status `retired`).
A collision answers 409 and names the next free sequence.

**`ports`** — the polymorphic port table from ADR-001 §9.

```
ports  id | owner_type | owner_id | port_name | port_kind
       | label | notes
       UNIQUE(owner_type, owner_id, port_name)
```

`owner_type` is a registry slug (`"network-devices"`, `"generic-entities"`,
`"patch-panels"`, …), `owner_id` the row id, `port_name` copies the panel
silkscreen (`ETH14`, `HDMI1`, `DP2`), `port_kind` ∈ `rj45` | `sfp` | `hdmi`
| `dp` | `usbc` | `tb` | `power` | `other`. No FK is possible on a
polymorphic owner — the ADR accepts that and keeps integrity at the CRUD
layer (owner must exist). `patch_panel_ports` and `device_interfaces` are
not dropped; the import maps them into `ports` and `cables` points at
`ports.id` from then on.

### 4. Columns added to existing kernel tables

**`entity_field_defs`** gains the constraint/metadata columns it lacks:

```
max_len        Integer  nullable
regex          String(300) nullable
enum_values    JSONB    nullable   -- closed list of allowed values
default_value  JSONB    nullable
unique_scope   String(10) NOT NULL default 'none'   -- none | domain | global
visible_in     JSONB    NOT NULL default '["grid","form"]'
immutable      Boolean  NOT NULL default false
```

`reference_target_type` already exists (it is the handoff's `ref_type`).
These columns are enforced by the generic CRUD layer on every create/update
of a `generic_entities` row: required, enum membership, `max_len`, `regex`,
and `unique_scope` (which writes/checks a `unique_claims` row).

**`cables`** gains the ADR-001 §9 record:

```
code                  String(20) UNIQUE   -- C-nnnn
media                 String(40)           -- cat6, hdmi21, dp14, usbc, ...
a_port_id             FK ports(id)        -- (port_a_id already exists as the
b_port_id             FK ports(id)           legacy polymorphic end)
media_category        String(60)
pair_or_fiber_count   Integer
fiber_color           String(30)
termination_hardware  String(60)
pathway               String(120)
service_status        String(30)
test_reference        String(120)
install_date          Date
work_order            String(60)
bundle_id             String(60)
label_printed         Boolean NOT NULL default false
reprint_required      Boolean NOT NULL default false
```

The legacy `port_a_type`/`port_a_id`/`label_a`/`label`/`media_type` columns
stay (documented as deprecated) so existing rows and the cable-sync service
keep working; new rows use the `ports` FK.

**`generic_entities`** gains `domain_id` (FK `domains.id`, nullable, indexed) —
the record's identity scope, which the `unique_claims` bucket keys on.

**`power_outlets`** gains the load link the handoff flagged as missing:
`load_type` (registry slug or generic type slug), `load_id`, so an outlet
names the device it feeds. The power budget (`capacity_w` / `allocated_w` /
`available_w` on every PSE) is computed at read time from the chain, never
hand-typed; the breaker schedule table comes in migration 0039.

### 5. What stays code

Only what cannot be a row without losing an invariant: the space hierarchy
and its FKs, the port/cable topology, the power chain, the unique claim
maintenance, and the audit log. Everything an operator would ever want to
vary — scope (`domains`), vocabulary (lookups, `entity_type_defs`), fields
(`entity_field_defs`), grammar (`naming_rules`), layouts
(`label_templates`) — is a row.

### 6. Migration path

1. **0038** (this slice): create `domains`, `naming_rules`, `label_templates`,
   `unique_claims`, `ports`; add `entity_field_defs` constraint columns; add
   the `cables` record columns; add the `power_outlets` load link. Register
   all new resources in `ENTITY_REGISTRY` so generic CRUD serves them.
2. **0039** (next): breaker schedule / distribution panel table, PSE power
   budget computed endpoint.
3. **Import**: the 3 CSVs (`assets.csv` 68 rows, `ports.csv` 231,
   `cables.csv` 125) load as `generic_entities` under `entity_type_defs`
   rows for the real classes; kernel rows (ports, cables) map into `ports`
   and `cables`. Domains `HQ`, `BR1`, `us-east-1`, `co-cun-1` come from the
   import, not from DDL.
4. **Backfill**: existing typed rows keep their tables; the import creates
   generic twins only where the roster actually has an asset, keyed by the
   short name in `unique_claims` so the hand-typed and imported records
   cannot diverge silently.

## Consequences

- Adding a class, field, domain, naming rule or label template is a POST,
  not a release. The Entity Type Builder becomes the primary admin surface.
- Uniqueness per domain becomes enforceable for JSONB-backed names without
  DDL; retired names stay blocked.
- The typed tables stop growing; the code stops accreting `generate_*`
  functions for new asset classes.
- Cost: two vocabularies coexist until the typed tables retire (typed
  columns vs. generic field defs); `naming.py` stays as the frozen legacy
  engine and must not gain new generators.
