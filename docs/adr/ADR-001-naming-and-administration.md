# ADR-001 — Identifiers, administration and labeling

- **Status:** proposed (pending ratification of the three open questions at the end)
- **Date:** 2026-12-15
- **Scope:** Virtualfactor estate — premises (HQ Tabio, branches), cloud (AWS, others), all assets, cables, ports, racks, power
- **Supersedes:** the naming sections of `IT Infrastructure Naming Conventions.xlsx`

## Context

The estate is administered today from eight Excel workbooks. The naming columns are
`CONCAT` formulas that mix location, role and OS into one string; six sheets carry
`#REF!` columns; the TIA paths that do survive are inconsistent (`…+f1aa01…` missing
`S1`, `…+f1s1aa01…` present) and some are truncated to `-`. The app (`vf-cmdb`)
re-implements the same grammar in `naming.py` (`generate_*()`), caps short names at 8
characters by truncating the prefix, has no uniqueness constraint, and does not
recalculate names when an abbreviation changes.

Physical labels are about to be printed (200+ cables, ports, devices, plus monitors,
docks, desktops, laptops, AV gear) and cannot be silently invalidated later.

## Decision

### 1. Governing standard

**ANSI/TIA-606-D (October 2021)** governs. 606-C (2017) and 606-B (2012) are historical.
606-E is in ballot and is not cited. Administration class: **Class 4** (multi-site).

### 2. Three identifiers per administered element

| | Theme name (friendly) | Short name | TIA path |
|---|---|---|---|
| Purpose | spoken, human-facing line on labels | labels, QR, hostnames, scripts | records, reports, drawings |
| Shape | curated word from a themed list | `<class 2-3><brand 3><sequence 1-3>` | `<location>.<short>[:<port>]` |
| Length | ≤ 12 chars | ≤ 8 chars | unrestricted |
| Case | as written | lowercase in register, UPPERCASE on labels | uppercase |
| Derived | no — chosen, never generated | yes | yes |
| Uniqueness | per domain | per domain | global |

**Themes follow the class family** (matching the existing workbooks, where the
facility is `Korriban` and a switch is `Myrmidon`):

- places, facilities, racks → Star Wars planets
- network gear → StarCraft II vocabulary
- computers → neuroscience terms (open question: workstations only, or also servers/VMs/containers)

Theme names are unique per domain, capped at 12 characters, chosen from a curated
word list held in the app (suggestion list, not auto-generated), and **never reused**:
a decommissioned asset leaves a tombstone so the next device does not inherit its
history. They are not derived from anything and never enter the TIA path.

**Invariant:** the short name is the *terminal segment* of the TIA path.
The path is location attributes joined to the stored short name; the short name never
contains location. Moving a rack rewrites the left half and leaves the label untouched.

Canonical path grammar (ratify):

```
<ORG><CLOUD><REGION><CAMPUS><BLDG>+<FLOOR><SECTION>.<RACK>-<UNIT>.<SHORT>[:<PORT>]
e.g. VFVSCC1HMM1+F1S1.AA01-32.PSGE1:ETH0
```

### 3. Immutability rule

Only **class, brand, sequence** may enter a short name. Role, OS, cluster, rack, unit,
IP, VLAN, owner, assigned user and location are attributes. (`psgehvpr1`, `vmopfw1`,
`cnit3ap1`, `ca…` are violations: `hv`/`pr`/`op` are role and OS.)

### 4. Domain layer

| Kind | Domain value | Notes |
|---|---|---|
| premises | `HQ`, `BR1`, … | the place name people say aloud |
| cloud | the provider region code, e.g. `us-east-1` | AWS native vocabulary; do not invent dialect |
| cloud scope | `us-east-1/<account>` | only if more than one AWS account exists |

Region and AZ are **attributes**, never part of an identifier. Store both the AZ name
(`us-east-1a`) and the **AZ ID** (`use1-az1`): AZ names map to different physical zones
per account; AZ IDs are consistent.

On-prem datacenter code mirrors the AWS shape without borrowing its vocabulary:
`co-cun-1` (ISO country + department + index); sections `co-cun-1a`. Rack = TIA grid
coordinate, two letters + two digits, referenced to the **front-right corner**
(`AA01`).

### 5. Codebook (closed lists)

Class codes: `rk` rack · `pp` patch panel · `mn` monitor · `dk` dock · `wk` desktop ·
`nb` laptop · `sw` switch · `rt` router · `ap` access point · `fw` firewall · `lb` load
balancer · `ps` physical server · `vm` virtual machine · `cn` container · `st` storage ·
`pdu` PDU · `up` UPS · `kvm` KVM switch · `rcv` AV receiver · `tv` display/TV.

Brand codes (3 chars, lowercase; deprecated codes retained with `replaced_by`, never
reused): `apl` Apple · `del` Dell · `hpe` HP/HPE · `len` Lenovo · `sam` Samsung ·
`lge` LG · `asu` Asus · `ace` Acer · `lgt` Logitech · `msf` Microsoft · `ank` Anker ·
`xmi` Xiaomi · `tpl` TP-Link · `lnk` Linksys · `com` 3Com · `ari` Arista ·
`sta` Starlink · `grn` generic/assembled · `onk` Onkyo.

Sequence: per (domain, class, brand), digits, no leading zero, 1–3 digits. Next value is
computed (`/naming/gaps`), never counted by hand.

### 6. Uniqueness and collisions

`UNIQUE(domain_id, short_name)` per entity table, plus one registry view spanning all
entity types. Collision at save → report and advance the sequence; never suffix letters.
Retired names are never reused.

### 7. Rename policy

- `naming_mode = manual` freezes a name (grandfathering).
- `label_printed` (bool) per labelable object; a rename on a printed object sets
  `reprint_required`. The app must surface this before saving.
- Old names remain resolvable through `former_names`.
- Nothing is printed before the migration below is applied.

### 8. Migration of existing short names (before first print)

| Current | Verdict | New |
|---|---|---|
| `swari1`, `swhpe1` | compliant | keep |
| `psgehvpr1` | role + OS inside | `psge1` |
| `vmopfw1` | OS inside | `vmpve1` |
| `cnit3ap1` | role + seq inside | `cnit1` |
| `watpow1` | OS inside | `watp1` |
| `skAntenasta1` (13 ch) | free-text role, over cap | `sksta1` |
| `sast1`, `sasa2` | one-letter class | `swsta1`, `swsta2` |

### 9. Cables — generic ports, two label sides

Ports belong to any owner (`owner_type`, `owner_id`), not to a per-device-type table:

```
ports    id | owner_type | owner_id | port_name | port_kind (rj45, hdmi, dp, usbc, …)
cables   id | code C-nnnn | media | port_a_id | port_b_id | length_m | …
```

Port names copy the panel silkscreen (`HDMI1`, `DP2`, `ETH14`). Media is a column
(`cat6`, `hdmi21`, `dp14`, `usbc`), never part of the ID. Cable labels print
`FROM <peer> / TO <local>` per tip, swapped at the far end. Cable ID `C-nnnn` is shared
across all cable classes; backbone runs may use `C-nnnn` as the run ID.

606-D record fields added to `cables`: `media_category`, `pair_or_fiber_count`,
`fiber_color` (OM orange/aqua, OS yellow), `termination_hardware`, `pathway`,
`service_status`, `test_reference`, `install_date`, `work_order`, `bundle_id` (PoE runs).

### 10. Power administration (606-D)

Elements `PSE`, `PSE-PT`, `PD`, `MPDS`, `PWM` are administered. Each **PSE carries a
power budget record** — capacity, allocated to active PDs, available — computed, not
typed. UPS → PDU → PSE → PD chain is recorded. Power cable labels carry equipment,
location and rating on both ends (`UPS1→PDU2`, `208V 100A`). PoE cable bundles get a
`bundle_id`.

### 11. Labels

Layout ceilings (measured, not spec-sheet): 12 mm ≈ 2–3 legible lines; 18 mm ≈ 3–4;
25×54 mm DYMO ≈ 4–5. Ports numbered left→right, top→bottom per panel.

```
18 mm device/port          12 mm cable flag              DYMO 25×54 asset
MYRMIDON                   C-0412                       AMYGDALA
SWARI1  [QR]               SWHPE1:ETH14                 WKAPL1
AA01-5                     > PSHPE1:ETH4                SER: C02XXXXXXX [QR]
```

Theme name goes on the 18 mm and DYMO labels when the asset has one; 12 mm cable flags
carry the short ID only (no room, and the key must be unambiguous).

QR: 25-module symbol at 180 dpi ≈ 10.6 mm (3 dots/module); does not fit 12 mm tape
(≈9.5 mm printable) → QR on 18 mm and DYMO only, never on cable flags. Payload = short
URL on a domain the owner controls with a redirect layer
(`https://<domain>/<SHORT>`, ≤ 30 chars); fallback = bare short ID. Never print the
LAN hostname. Human-readable ID is always printed beside the QR.

Media: `TZe-FX` flexible ID for cable wraps, `TZe-S` strong adhesive for outdoor
cameras, `HSe` heat-shrink for permanent panel work, DYMO 25×54 for flat assets.
Requirement basis (606-D): UL-969 recognized tape, 50 erase-cycle abrasion, 2 h
chemical/water, hot/cold adhesion, UV/heat/rain fade resistance.

### 12. Out of scope (declared, not silently omitted)

Firestopping identifiers, bonding/grounding elements (if ever labeled: `PBB`, `SBB`,
`RBB`, `TBC`, `BBC` per TIA-607-C), pathways as administered objects, 606-E.

## Consequences

Schema: `UNIQUE(domain_id, short_name)`; `former_names`; `label_printed` /
`reprint_required`; `ports` generic table + cable endpoint FKs; cable record fields
from §9; `power_budget` on PSE; `fiber_color`, `grid_ref` semantics, `panel.port_count`.

App: naming rules editable as data (template + codebook) with dry-run and impact
report; `_cap_short_name` must preserve the sequence; sequence scoped per
(domain, class, brand); abbreviation edits must not silently rewrite printed names.

Process: workbooks flattened to values; names derived by the same rules, not typed;
the Excel is archived read-only after import.

## Open questions

1. QR host: domain owned with redirect vs bare ID (decide before first print).
2. More than one AWS account? (determines `region/account` in the domain key)
3. AV scope: is `tv`, `kvm`, `rcv` the full set, or also speakers/projector/streaming box?

## References

- ANSI/TIA-606-D (Oct 2021) — governing; 606-C (2017) and 606-B (2012) historical.
- Siemon, "ANSI/TIA-606-C" (change list vs 606-B, incl. TIA-5048, remote powering annex,
  bonding renames per TIA-607-C).
- ictdesignpartners.com "TIA-606-D Labeling Guide" (edition status checked 2026-08-29).
- Brother / BICSI-CALA deck "Etiquetado basado en estándares" (Nov 2026) — power
  elements and budget, rack grid reference, label material requirements.
- Caveat: the standard text is paywalled; clause-level verification against a purchased
  copy is required before quoting in deliverables.
