# ADR-003 — Unattended netboot provisioning (UEFI HTTP Boot)

- **Status:** proposed (pending ratification of the three open questions at the end)
- **Date:** 2026-12-30
- **Scope:** unattended network boot of the two home servers and the VMs they host,
  driven from vf-cmdb; excludes Macs (ABM/ADE, not PXE — issue #24)
- **Relates to:** ADR-002 (kernel vs generic boundary — the new tables below are
  kernel, the provisioned hosts are generic entities); `docs/OPERATIONS.md` §7
  (trust model); `docs/DEPLOYMENT_MANUAL.md` (deploy shape)
- **Chain from:** alembic head `0040_vlan_number_per_site`
  (`backend/alembic/versions/0040_vlan_number_per_site.py:9-10,18-19`; verified —
  no later revision down-revises it, so the provisioning migration chains from there)

## Context

The estate gains two home servers plus their VMs that must reach an installer over
the network with no one standing at a keyboard. Macs are out of scope (ABM/ADE —
issue #24 "Out" list). Nothing in the codebase provisions today: grep over
`backend/app`, `docs/OPERATIONS.md` and `docs/DEPLOYMENT_MANUAL.md` for
`pxe|dhcp|netboot|tftp|ipxe|wimboot|8081` returns zero hits (verified 2026-12-30).

Facts that constrain the design:

1. **The CMDB runs on the estate it provisions.** The manual deploys the stack as
   rootless Podman Quadlets on a Proxmox VM (`docs/DEPLOYMENT_MANUAL.md:16-20,27-34`),
   i.e. on one of the servers being booted. Boot services must survive the CMDB
   host's own reboot/reinstall.
2. **Rootless-only.** The deployment model is rootless Podman Quadlet
   (`docs/DEPLOYMENT_MANUAL.md:292-297`); ports < 1024 and privileged DHCP sockets
   (67/69) are unavailable to the app's user namespace.
3. **The backend container is sandboxed by design.** It "runs rootless and never
   calls `podman` or `systemctl`" — privileged actions happen in host-side systemd
   units behind a bind-mounted state dir (`docs/OPERATIONS.md:46-54`); the self-update
   path is exactly such host-side units, a oneshot service driven by `.path`/`.timer`
   (`docs/OPERATIONS.md:180-182`). A boot server cannot live inside the backend and
   cannot be (re)started by it.
4. **No authentication, no credentials in the DB.** The app is deliberately
   unauthenticated on a private LAN (`docs/OPERATIONS.md:248-255`). Credentials are
   Bitwarden references, never stored plaintext
   (`backend/app/models.py:1626-1631`; `backend/app/lifecycle_sync.py:11-14`;
   `docs/OPERATIONS.md:291-294` "No secret is ever stored or logged by vf-cmdb").
   Boot infrastructure inherits both rules.
5. **No MAC column exists today.** `DeviceInterface` has no MAC field at all
   (`backend/app/models.py:1067-1096` — the full column list has none), and no other
   model carries one. A generic "MAC Address" field is expressible as an
   `entity_field_defs` text field (storage primitives are text/number/boolean/date/
   reference/file — `backend/app/models.py:58-63`), so where the MAC lives is a real
   choice, not a given.
6. **Ports are polymorphic.** `ports.owner_type/owner_id`
   (`backend/app/models.py:886-900`) means a boot NIC can be recorded on any owner
   without a per-device-type table.

## Decision

### 1. Boot chain: UEFI HTTP Boot primary, TFTP fallback, no DHCP

- **Primary: UEFI HTTP Boot.** The server firmware fetches the boot program from
  `http://<cmdb-host>:8081/...` — plain HTTP from a high port, needing no DHCP
  option rewriting and no root port. 8081 is free: the UI is on 8080 and the API on
  8000 (`.env.example:24,31`).
- **Fallback: TFTP on a high port** (e.g. 8082) for firmware that rejects a port
  in the boot URL. Reaching it requires pointing the NIC's "next server" at the
  CMDB host some other way — see open question (b). No DHCP/PXE proxy is built or
  reconfigured in the primary path.
- **Chain:** UEFI firmware → HTTP Boot fetches iPXE → iPXE fetches the rendered
  menu from the CMDB → netboot.xyz-style OS menu or an autoinstall/autoexec entry
  (issue #24 "In" scope).

### 2. ONE rootless quadlet container, cached assets only

A single additional Quadlet unit, `vf-cmdb-netboot` (a fifth `.container` file
next to the existing four under `deploy/quadlet/`, the install of which is
documented at `docs/DEPLOYMENT_MANUAL.md:332-336`), serves locally cached iPXE
binaries, netboot.xyz kernel/initrd, ISO payloads and the TFTP fallback tree from a
bind-mounted host directory (same `$HOME/vf-cmdb/...` convention, with its own
directory so the asset cache survives image pulls). It is started by the host, like
every privileged thing — never by the backend.

**The backend never serves binaries.** The FastAPI container stays what it is
(`docs/OPERATIONS.md:48`); it renders *text* (menus, autoinstall seeds, iPXE chain
scripts) from inventory and hands the Quadlet the files. Boot assets are refreshed
by a script, not served through the app.

### 3. MAC is the boot identity; an operator claim binds MAC → device

A machine on the wire identifies itself only by its NIC MAC. The workflow is:

1. The netboot container logs every PXE/HTTP boot request (MAC → requested URL).
2. Unknown MACs get the generic netboot.xyz menu — never a hosted installer.
3. In the CMDB UI, the operator **claims** the MAC for a device record. The claim
   is the binding that turns "a machine booted" into "this device booted".
4. Once claimed, the menu served to that MAC is rendered from the device record.

The MAC lives *somewhere* — open question (a); the claim table itself (below) is
unaffected by that choice. `unique_claims`
(`backend/app/models.py:880-883`, `backend/app/models.py:1575-1593`) is the
existing pattern for uniqueness-as-data if the MAC should be unique per domain.

### 4. Menu + autoinstall rendered from existing inventory fields

No new inventory schema for this. The renderer reads fields that already exist:

- **OS target:** `physical_servers.os_family_id` / `os_version_id`
  (`backend/app/models.py:1125-1126`) or `os_distribution`
  (`backend/app/models.py:1164`; same on `virtual_machines` at 1206) selects the
  menu section and the autoinstall cloud-init/seed profile.
- **Identity:** `vf_short_name` (`backend/app/models.py:1132` — physical;
  1182 — VM) becomes the machine hostname; `theme_name` (1139/1188) is the
  human-facing label on the menu entry.
- **Network:** `management_ipv4` / `management_fqdn`
  (`backend/app/models.py:1141,1143`) seed the post-install network config;
  `ilo_ipmi_ipv4` (1144) is shown next to the boot entry for out-of-band work.
- **Generic entities:** `attributes` JSONB
  (`backend/app/models.py:1610-1612`) plus the same promoted columns
  (`os_distribution` 1638, `ansible_facts` 1635) — the renderer branches on
  `entity_type_id` (1606-1608).
- **Bootstrap variables:** `ansible_facts` from the last Gather_Facts_Sync run
  (`backend/app/models.py:1161,1203,1635`; mechanism in
  `backend/app/lifecycle_sync.py:16-20`) pre-fills anything the installer could
  otherwise ask about.

### 5. Two new kernel tables

Both chain from `0040_vlan_number_per_site`; both are kernel per ADR-002 §1
(run history is referenced by other records and must not be hand-editable JSONB):

```
netboot_configs  id | device_type | device_id   -- polymorphic, like ports.id/owner
                 | claimed_mac UNIQUE            -- the boot identity
                 | os_profile | menu_entry | enabled | claimed_at | notes
netboot_runs     id | config_id FK netboot_configs | started_at | finished_at
                 | outcome (claimed|installed|semaphore_ok|failed)
                 | log_excerpt Text
```

Shapes mirror the polymorphic-owner convention already accepted for `ports`
(`backend/app/models.py:886-900`, ADR-002 §3). Column-level detail is the next
slice's work; this ADR fixes only the names, the UNIQUE claim, and that runs are
recorded per config. **No migration is written in this slice.**

### 6. Finish and register with Ansible/Semaphore

Post-install configuration is an Ansible run via Semaphore — the client and the
sync path already exist: `backend/app/semaphore_client.py:34-59` (Bearer-token
REST client) and `backend/app/lifecycle_sync.py:61-98` (per-record single-host
inventory, upserted on create/update, gated on the `ansible_managed` capability —
`backend/app/models.py:71-81`). A device registers itself back into CMDB through
the same facts-ingest endpoint the lifecycle sync already targets
(`backend/app/lifecycle_sync.py:16-20`, `docs/OPERATIONS.md` §8 pattern). No new
automation transport.

## Consequences

**Becomes true once this lands:**

- A bare server with UEFI HTTP Boot pointed at the CMDB host reaches a
  CMDB-rendered boot menu with zero DHCP changes and zero standing infrastructure
  beyond one quadlet.
- Every provisioned device has a run history in the UI, keyed to the device record.
- Provisioning works offline — assets are cached locally (issue #24 acceptance).

**Operating burden (accepted):**

- **Asset cache must be refreshed by hand**: iPXE binaries, netboot.xyz payload
  and OS images go stale in the bind-mounted cache; a refresh script is part of the
  deployment, and "menu shows an OS whose image is no longer cached" is an expected
  state to recognize.
- **A claim step in the UI** becomes part of every deploy: no device boots into its
  installer until someone maps the MAC. That is deliberate — an unclaimed MAC must
  never reach a hosted installer.
- One more container to watch in `podman ps` and in backup/DR review.

**Security note (inherited, not new):** boot services are **unauthenticated on the
home LAN by design**, consistent with the app's trust model
(`docs/OPERATIONS.md:248-255`, `docs/DEPLOYMENT_MANUAL.md:394-398`). Anyone on the
LAN can (a) boot the generic netboot.xyz menu, (b) fetch cached payloads, and (c)
see the rendered menu of any *claimed* MAC by presenting that MAC. What this implies
and what is out of scope by design:

- No secrets go into the boot payload. Autoinstall seeds carry only inventory
  fields (§4); admin credentials are injected later by Semaphore/Bitwarden at run
  time (`backend/app/lifecycle_sync.py:11-14`), never baked into the menu or seed.
- Claim hijack is possible on a hostile LAN (spoof a claimed MAC, receive its
  installer). Accepted for a single-user private LAN, same as the no-auth API;
  revisit if the boot services are ever reachable beyond the home LAN.

## Open questions (decisions the owner must make — NOT settled)

**(a) Where does the MAC live?** There is no MAC column anywhere today
(`backend/app/models.py:1067-1096`). Options:

1. *New kernel column* (e.g. `netboot_mac` on `physical_servers`/`virtual_machines`).
   Pros: typed, indexed, join-free. Cons: violates ADR-002 §2's freeze ("no new
   columns" on the typed asset tables — `docs/adr/ADR-002-metadata-driven-core.md`,
   "Freeze the typed asset tables") unless the freeze is amended, and needs a column
   on every provisionable table.
2. *`ansible_facts` JSONB* (`backend/app/models.py:1161,1203,1635` — a
   `macaddress` key is already the shape Ansible reports). Pros: zero schema,
   arrives free from fact sync. Cons: not query-able/index-able without GIN
   containment lookups, and it is overwritten by every fact run — a hand-claimed
   pre-provision MAC and a post-install MAC can diverge silently.
3. *Generic-entity attribute* (`entity_field_defs` "MAC Address" text field —
   models.py:58-63 shows any named field still resolves to one of six primitives).
   Pros: matches ADR-002's direction (fields are rows, not columns). Cons: only
   covers records that are `generic_entities`; the typed legacy tables stay blind.

**Recommendation: option 3**, with the binding itself in `netboot_configs`
(any device type, typed or generic), falling back to option 2's `macaddress` fact
as the auto-suggested value in the claim dialog. But this changes the migration —
option 1 requires unfreezing ADR-002 §2, so the owner decides.

**(b) Is a proxyDHCP bind on the home LAN acceptable as a fallback?** If a server's
firmware rejects the `:8081` port in the HTTP Boot URL, the standards-true
fallback is a proxyDHCP responder (port 4011-style, replying only to clients that
ask for network boot) next to the existing router's DHCP. Options: (i) accept a
second rootless container acting as proxyDHCP; (ii) use TFTP-on-high-port only,
which still needs *something* to point the NIC at the server; (iii) pre-stage boot
URLs in each server's UEFI firmware by hand (one-time, per box).

**Recommendation: (iii) pre-staging** for the two home servers (it is two boxes,
once) and (i) proxyDHCP only if pre-staging proves insufficient — it adds a
privileged-ish service on the LAN that this ADR deliberately avoids in the primary
path. Open because firmware behaviour on the actual boxes is unverified.

**(c) Windows/wimboot now or deferred?** Issue #24 lists netboot.xyz + iPXE/
wimboot in scope. Options: (i) include a wimboot path in slice 2 (Windows boot
assets are large, licensing-sensitive and the autoinstall equivalent —
unattend.xml — is a second templating dialect); (ii) defer to a later slice; (iii)
defer Windows to netboot.xyz's own online menu (no local wimboot work at all).

**Recommendation: (ii) defer** — the two home servers and VMs are Linux targets;
wimboot adds a second renderer and asset pipeline for zero currently-scheduled
hosts. Open because issue #24's "In" list names wimboot explicitly.

## Alternatives considered

- **proxyDHCP-only** (no HTTP Boot): one extra LAN-resident service answering
  PXE on every boot query, even for machines nobody is provisioning, and it must
  stay up for the menu to exist. Second choice: it is the fallback (open question
  b), not the primary.
- **PXE + TFTP only** (classic 66/67): requires a DHCP server to hand out
  `next-server`/`filename`, i.e. building or reconfiguring DHCP — explicitly
  rejected by this ADR, and TFTP's multicast/blocksize quirks plus the root port
  69 conflict with the rootless constraint.
- **iPXE from a USB key**: works with zero network services and honours the
  claim-based workflow (the key's MAC is passed on chain), but a USB key does not
  scale to the VMs (they boot from disks/virtio, not keys), and it defeats the
  "driven from vf-cmdb as a visual workflow" goal — the menu source leaves the
  CMDB's control. Kept as a break-glass path, not the design.

## References

- Issue #24 — scope (home servers + VMs, Macs excluded, netboot.xyz/iPXE/wimboot,
  Semaphore post-config, run history).
- `docs/adr/ADR-001-naming-and-administration.md` — identifier conventions the
  rendered hostnames follow.
- `docs/adr/ADR-002-metadata-driven-core.md` — kernel/generic boundary; typed-table
  freeze constrains open question (a).
- `backend/app/models.py:886-900` (polymorphic `ports`), `:1067-1096`
  (`DeviceInterface`, no MAC), `:1111-1165` / `:1168-1207` (server/VM inventory
  fields), `:1596-1639` (`generic_entities` hooks), `:880-883` (`unique_claims`).
- `backend/app/semaphore_client.py`, `backend/app/lifecycle_sync.py` — the
  existing Semaphore integration reused for finishing and registering hosts.
- `docs/OPERATIONS.md` §1 (container↔host trust boundary), §7 (no-auth trust
  model), §8 (Bitwarden credential resolution).
- `docs/DEPLOYMENT_MANUAL.md` §9 (rootless Quadlet deploy shape, state dir).
