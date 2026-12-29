# Virtualfactor IT CMDB

A self-hosted **Configuration Management Database** for the Virtualfactor home /
lab network. It tracks sites, racks, power, cabling, compute (physical servers,
VMs, containers, workstations), networking (VLANs, IPv4/IPv6 subnets, network
devices, interfaces) and IP address management — with **auto-generated naming**
(VF long/short names and TIA-606-B labels), a **full audit changelog**, an
**IPAM next-free-IP** helper, and a **live Ansible dynamic inventory**.

> Single-user, home-network deployment — **no authentication** by design.

---

## Architecture

```
                    ┌──────────────────────────────────────────┐
  Browser  ──8080─▶ │  frontend   React 18 + Vite + AG Grid      │
                    │             served by Nginx                │
                    │             /api/* ─┐ (reverse proxy)      │
                    └─────────────────────┼──────────────────────┘
                                          ▼
                    ┌──────────────────────────────────────────┐
  Ansible  ──8000─▶ │  backend    FastAPI + async SQLAlchemy     │
  (inventory)       │             Alembic migrations + seeding   │
                    └─────────────────────┬──────────────────────┘
                                          ▼
                    ┌──────────────────────────────────────────┐
                    │  db         PostgreSQL 16 (inet/cidr/jsonb)│
                    └──────────────────────────────────────────┘
  pgAdmin ──5050─▶  optional DB admin UI
```

| Service   | Tech                                   | Port  |
|-----------|----------------------------------------|-------|
| frontend  | React 18, TypeScript, Vite, AG Grid, Tailwind, Nginx | 8080 |
| backend   | Python 3.11, FastAPI, SQLAlchemy 2 (async), Alembic  | 8000 |
| db        | PostgreSQL 16                          | 5432  |
| pgadmin   | pgAdmin 4                              | 5050  |

---

## Deployment, operations & disaster recovery

Full guides for standing up and running the test environment on Proxmox live in
[`docs/`](docs/) and [`deploy/`](deploy/):

| Guide | Purpose |
|-------|---------|
| [`docs/DEPLOYMENT_MANUAL.md`](docs/DEPLOYMENT_MANUAL.md) | First-time **manual** deploy on Proxmox + Ubuntu 22.04, incl. VS Code Remote-SSH |
| [`docs/WINDOWS_HYPERV.md`](docs/WINDOWS_HYPERV.md) | **Laptop test VM on Hyper-V** (one command) + **migrate to Proxmox** (one command) |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | **Auto-update** loop + **continuous code review** (CI/CD) + day-2 ops |
| [`docs/DISASTER_RECOVERY.md`](docs/DISASTER_RECOVERY.md) | **Backups** and rebuild-from-nothing **recovery** runbook |
| [`deploy/scripts/bootstrap.sh`](deploy/scripts/bootstrap.sh) | One-shot: fresh VM -> running stack + timers + firewall |
| [`deploy/hyperv/`](deploy/hyperv/) | **Windows/Hyper-V** zero-touch VM + migration-to-Proxmox scripts |
| [`deploy/ansible/`](deploy/ansible/) | **Repeatable** remote deploy from your workstation (idempotent) |
| [`deploy/cloud-init/`](deploy/cloud-init/) | **Zero-touch** VM provisioning via Proxmox cloud-init |
| [`deploy/proxmox/import-from-hyperv.sh`](deploy/proxmox/import-from-hyperv.sh) | Import a Hyper-V-exported disk into Proxmox in **one command** |

**TL;DR — first time (manual):** follow `docs/DEPLOYMENT_MANUAL.md`, or on a fresh
VM just run:
```bash
bash <(curl -fsSL https://raw.githubusercontent.com/jallamasc/vf-cmdb/master/deploy/scripts/bootstrap.sh)
```
This installs Podman, deploys the stack (systemd/Quadlet), and enables the daily
auto-update and twice-daily backup timers. After that, merges to `master` roll out
automatically and the server can be rebuilt in minutes from a backup archive.

## Quick start (Podman)

Requires **Podman 4.x+**. For the compose workflow you also need either the
built-in `podman compose` (Podman 4.7+) or the `podman-compose` Python tool.
Podman runs **rootless** and **daemonless** — no root daemon, no `docker` group.

```bash
git clone <your-repo-url> vf_cmdb
cd vf_cmdb

cp .env.example .env
# edit .env and set a real POSTGRES_PASSWORD

# Ansible Semaphore (Phase 5) has no hardcoded default password/key — podman
# compose refuses to start it until both are generated into .env:
openssl rand -base64 24 | tr -d '/+=' | cut -c1-24   # -> SEMAPHORE_ADMIN_PASSWORD
openssl rand -base64 32                              # -> SEMAPHORE_ACCESS_KEY_ENCRYPTION
# paste each into the matching line in .env

# easiest — the helper script picks up podman compose / podman-compose for you:
./deploy-podman.sh up

# ...or call compose directly:
podman compose -f podman-compose.yml up -d --build
```

On first start the backend automatically:

1. waits for PostgreSQL to be healthy,
2. runs the Alembic migration (creates every table),
3. seeds the reference data and the imported inventory (idempotent — safe to
   re-run),
4. starts the API.

Then open:

* **Web UI**  → http://localhost:8080
* **API docs** → http://localhost:8000/docs
* **pgAdmin**  → http://localhost:5050
* **Semaphore** → http://localhost:3000 (log in with `SEMAPHORE_ADMIN` /
  `SEMAPHORE_ADMIN_PASSWORD` from `.env`)

### Two ways to run on Podman

| Approach | Command | Best for |
|----------|---------|----------|
| **Compose** | `./deploy-podman.sh up` / `podman compose -f podman-compose.yml up -d` | quick start, dev, familiar workflow |
| **Quadlet (systemd)** | `./deploy-podman.sh quadlet` | always-on production; native auto-start, journald logging |

The **Quadlet** units in `deploy/quadlet/` are the Podman-native way to run the
stack as systemd services — they replace Docker's `restart:` policy with proper
systemd supervision. See "Production: Quadlet + systemd" below.

### Deploying on a Proxmox Ubuntu VM

1. Create an Ubuntu 22.04/24.04 VM in Proxmox and install Podman:
   ```bash
   sudo apt-get update
   sudo apt-get install -y podman
   # optional compose front-end:
   sudo apt-get install -y podman-compose      # or: pip install podman-compose
   ```
   (On Fedora/Rocky/RHEL: `sudo dnf install -y podman podman-compose`.)
2. Copy this project onto the VM (git clone or `scp`).
3. `cp .env.example .env`, set a strong `POSTGRES_PASSWORD`, generate
   `SEMAPHORE_ADMIN_PASSWORD`/`SEMAPHORE_ACCESS_KEY_ENCRYPTION` (see Quick
   start above — no default is shipped for either), and (recommended) set
   `CORS_ORIGINS` to the UI URL, e.g. `http://cmdb.home.lan:8080`.
4. `./deploy-podman.sh up` (or the Quadlet path for always-on). Note:
   `deploy/scripts/bootstrap.sh` generates all three secrets automatically
   if `.env` doesn't exist yet — this manual walkthrough is for when you
   want to control the values yourself.
5. Point a DNS record (e.g. `cmdb.home.lan`) at the VM, or use its IP.

Everything runs rootless — no `sudo` needed for day-to-day operation.

### Production: Quadlet + systemd

Quadlet lets systemd manage the containers natively (auto-start on boot,
restart on failure, `journalctl` logs). One command installs and starts them:

```bash
./deploy-podman.sh quadlet
```

This builds the backend/frontend images, copies the units from
`deploy/quadlet/` into `~/.config/containers/systemd/`, runs
`systemctl --user daemon-reload`, and starts the services. To keep them running
after you log out of the VM:

```bash
loginctl enable-linger "$USER"
```

Manage them like any systemd service:

```bash
systemctl --user status  vf-cmdb-backend.service
systemctl --user restart vf-cmdb-frontend.service
journalctl --user -u vf-cmdb-db.service -f
```

---

## Everyday operations

Using the helper script (delegates to whichever compose front-end is present):

```bash
./deploy-podman.sh ps        # running containers
./deploy-podman.sh logs      # follow all logs
./deploy-podman.sh restart   # rebuild + restart
./deploy-podman.sh down      # stop & remove (named volumes survive)
```

Or with Podman directly:

```bash
# status / logs
podman ps --filter name=vf_cmdb_
podman logs -f vf_cmdb_backend

# update after pulling new code
git pull
podman compose -f podman-compose.yml up -d --build

# tear down (KEEPS data — named volumes survive)
podman compose -f podman-compose.yml down

# tear down AND wipe the database
podman compose -f podman-compose.yml down -v
```

### Database backup & restore

```bash
# backup
podman exec -t vf_cmdb_db pg_dump -U vfcmdb vfcmdb > cmdb_backup_$(date +%F).sql

# restore (into a fresh/empty db)
cat cmdb_backup_2026-07-20.sql | podman exec -i vf_cmdb_db psql -U vfcmdb vfcmdb
```

The Postgres data also lives in the `pgdata` named volume, so it persists across
container recreation unless you run `... down -v`.

---

## Features

### Auto-generated naming
Names are derived from the reference lookups (organization, cloud, region,
campus, building, floor/section, device type, brand, role, OS, sequence). When
you create or edit a record the backend regenerates:

* **VF long name**  e.g. `VFVSCCHMM1+F1S1AA01PSGEHVPR1`
* **VF short name** e.g. `psgehvpr1`
* **TIA-606-B label**

The **Naming Conventions** page lets you edit every abbreviation; new names use
the updated values immediately. Try `GET /api/v1/naming/generate` to preview a
name from parts.

### Audit changelog
Every create / update / delete is written to `change_log` (old value → new
value, timestamp, source). Facts pushed in by Ansible are tagged
`ansible_callback`; UI edits are `web_ui`. Browse and filter them on the
**Changelog** page or via `GET /api/v1/changelog`.

### IPAM
* Per-subnet **utilisation** with a colour bar (`/ipam/subnets/{id}/utilization`).
* **Next free IP** button that returns the lowest unused address, respecting the
  configured range (`/ipam/subnets/{id}/next-ip`).
* IP addresses are **colour-coded by network zone** (management, servers,
  storage, services, cluster, dmz, lan, wlan, vpn, public, private).

### Visual rack view
Front-elevation, unit-by-unit diagram of each rack, colour-coded by device type.

### Ansible integration
* **Dynamic inventory** at `GET /api/v1/ansible/inventory`, grouped by role,
  site, OS and type — served to Ansible by `ansible/cmdb_inventory.py`.
* **Fact write-back** via `POST /api/v1/devices/{type}/{id}/facts`.

See [`ansible/README.md`](ansible/README.md) for full usage.

### Bulk CSV/Excel import
Upload CSV or XLSX files to create multiple records at once, with column mapping, dry‑run validation, and transactional rollback on any error.

* **Web UI**: Navigate to **Bulk Import** under the Reference / Admin section.
* **File format**: First row must be column headers. Headers are matched case‑insensitively and normalized (spaces/dashes to underscores). Unknown columns are ignored.
* **Endpoints**:
  * `POST /api/v1/imports/{slug}/preview` – dry‑run validation, returns mapping and per‑row errors.
  * `POST /api/v1/imports/{slug}/apply` – transactional apply; if any row fails, the entire import is rolled back.
* **Example CSV for organizations**:
  ```csv
  full_name,abbreviation,description
  Acme Corporation,ACME,Global manufacturer
  Beta Labs,BETA,Research division
  ```

* **Limits**: Files are limited to 10 MiB and 10 000 rows by default; these values can be changed via the `IMPORT_MAX_FILE_BYTES` and `IMPORT_MAX_ROWS` environment variables.

---

## Data import & the WLAN correction

The seed data was imported from the six source spreadsheets (naming
conventions, IPv4/IPv6 networking, firewall port config, computing inventory,
rack layout). During import the invalid WLAN network **`192.169.x.x`** was
corrected to the intended private range **`192.168.x.x`**, host bits on CIDRs
were canonicalised, and malformed IP/range values were cleaned. Re-running the
seeder is idempotent.

---

## REST API cheat-sheet

Base path: `/api/v1`

| Method | Path                                   | Purpose                          |
|--------|----------------------------------------|----------------------------------|
| GET    | `/meta/entities`                       | List all CRUD resources          |
| GET/POST/PATCH/DELETE | `/{resource}` `/{resource}/{id}` | Generic CRUD per entity |
| GET    | `/dashboard/summary`                   | Counts + recent changes          |
| GET    | `/changelog`                           | Audit log (filterable)           |
| GET    | `/ipam/subnets/{id}/next-ip`           | Next free IPv4                    |
| GET    | `/ipam/subnets/{id}/utilization`       | Subnet utilisation               |
| GET    | `/naming/generate`                     | Preview a generated name         |
| GET    | `/ansible/inventory`                   | Ansible dynamic inventory        |
| POST   | `/devices/{type}/{id}/facts`           | Write facts back (Ansible)       |
| GET    | `/exports/{slug}?format=csv\|xlsx`      | Download an inventory export (CSV/XLSX) |
| POST   | `/imports/{slug}/preview`               | Dry‑run validation of CSV/XLSX file |
| POST   | `/imports/{slug}/apply`                 | Transactional apply of validated file |

Resource slugs use hyphens, e.g. `physical-servers`, `subnets-ipv4`,
`network-devices`, `device-interfaces`, `ip-assignments`. Full list at
`GET /api/v1/meta/entities` or in the interactive docs at `/docs`.

### Inventory export (issue #29)

Download any resource as a CSV or XLSX file — the same rows and columns the
listing grid shows:

    GET /api/v1/exports/physical-servers?format=xlsx

Optional filters: `site_id`, `rack_id` (exact match — honoured **only when
the entity actually has that column**; passed on an entity without it they
are ignored) and `q` (a plain case-insensitive **substring** across every
column). The filters are applied in Python *after*
`crud.list_items(limit=5000)`, so `q` is NOT the grid's subsequence-fuzzy
client search — the two can disagree on edge cases. The listing toolbar's
"Export CSV / Export XLSX" buttons hit this endpoint with the grid's current
search text plus the site/rack scope a page passes as `listParams` (the
site-filtered listing pages do). Grids driven by a `dataSource` — the
device-dashboard relation tabs — show a filtered slice this endpoint cannot
express, so those tabs have the export buttons **disabled** rather than
silently downloading the whole table; whole-table exports live on the
entity's own listing page (slice-aware export is a planned follow-up).
CSV is streamed row by row; XLSX is built
up in memory before the download starts (bounded by the same 5000-row cap).
The response carries
`Content-Disposition: attachment; filename="<slug>-<date>.<ext>"`. PDF
export is a planned follow-up.

Cell values beginning with `=`, `+`, `-`, `@`, tab or CR are prefixed with a
single quote on download, so spreadsheet input cannot be smuggled in as a
live formula ("CSV injection").

---

## Local development (without containers)

**Backend**

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# point at a running Postgres:
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5432 \
       POSTGRES_USER=vfcmdb POSTGRES_PASSWORD=vfcmdb POSTGRES_DB=vfcmdb
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8000
```

**Frontend**

```bash
cd frontend
npm install
npm run dev      # Vite dev server, proxies /api → 127.0.0.1:8000
```

**Backend, containerized (needed for stencil conversion)**

The bare host `uvicorn` flow above is fine for almost everything, but the
stencil-import feature (`POST /api/v1/stencil-library/fetch`) shells out to
`vss2svg-conv`, a CLI built from source in `backend/Containerfile` (see that
file's Phase 4 Sub-phase E comment). It can't be installed on macOS, and
isn't installed on a bare Linux host either — only inside the built image.
Calling that endpoint from the host `uvicorn` process above always returns
`503 vss2svg-conv is not installed on this host`.

`backend/dev-container.sh` runs the backend inside that image instead, with
a live-reload loop over `backend/app/`, while still talking to whatever
Postgres container you already run for day-to-day dev:

```bash
cd backend
./dev-container.sh up      # build (first run only) + start, serves :8001
./dev-container.sh logs    # follow logs
./dev-container.sh down    # stop; leaves Postgres/the shared network alone
```

By default it targets a Postgres container named `vf_cmdb_dev` and serves
on `http://localhost:8001` (override via `PG_CONTAINER` / `DEV_BACKEND_PORT`
env vars — see `./dev-container.sh --help`). On Podman Desktop for macOS, a
checkout living outside the Podman machine VM's default shared paths (e.g.
on a secondary/external volume) can't use a normal bind mount; the script
detects this and transparently falls back to a `podman cp` + `fswatch`
push loop that gives the same "edit on host, backend reloads" behavior
without needing to recreate the Podman machine (which would wipe its disk —
every existing container and volume on it).

---

## Browser compatibility

Both the dev server (Vite, port 5173) and the production container (nginx,
port 8080) proxy `/api/*` to the backend, so the frontend always talks to the
API **same-origin** from the browser's point of view — there is no
cross-origin request in any supported deployment topology, and the app has
no cookie/session-based auth (every request is a plain, credential-less JSON
call).

Phase 5 audited and fixed one real issue found during that review: the
backend's CORS middleware combined `allow_origins=["*"]` with
`allow_credentials=True`, which is an invalid combination per the Fetch spec
(a strict/privacy-hardened browser is entitled to reject it). Since nothing
here needs credentialed cross-origin requests, `allow_credentials` is now
`False`, which removes the invalid combination outright.

If you still see a problem in a hardened browser profile (e.g. Brave with
Shields set to aggressive/strict), please report the concrete symptom along
with:
1. Any errors in the browser's DevTools **Console** tab.
2. Any blocked requests visible in DevTools **Network** tab (status, and
   whether it's blocked by the browser itself vs. a non-2xx server response).
3. Whether **Shields → "Upgrade connections to HTTPS"** (or the equivalent
   strict-transport setting) is enabled — if the app is only served over
   plain HTTP, that setting can force an HTTPS attempt that times out before
   falling back, which looks like the site being unreachable.
4. Whether the request is being made against the proxied origin (port
   5173/8080) rather than the backend's own port (8000) directly — hitting
   the backend port directly *is* a genuine cross-origin request and isn't
   the supported access pattern.

## Adding a second site

The CMDB is multi-site end to end (issue #33): most listings — devices,
racks, cables, patch panels — carry a **Site** filter in their toolbar, and
the same scoping is available server-side on every generic listing endpoint
as `GET /api/v1/{resource}?site_id=<id>`. A few honest exceptions:

- **Power devices** have no listing-level Site filter (they are scoped by
  their parent rack, which already belongs to a site); the `?site_id=`
  query param still works on the endpoint.
- **IPAM listings (subnets, VLANs)** filter client-side — the toolbar
  Site select narrows the already-loaded rows in the browser rather than
  round-tripping to the server.
- **Entities without a `site_id` column** (sites themselves, lookups,
  naming catalogue entries) ignore the `?site_id=` param by design — there
  is nothing to scope.

To put a second site into service:

1. **Create the site** — Sites page → Add row (or `POST /api/v1/sites`).
   Fill in organization / region (the naming engine derives the site code,
   e.g. `vfmde1`, from the abbreviation chain, and the counters of two sites
   sharing a prefix stay independent). Datacenter, floor and rack records
   then hang off the new site as usual.
2. **Scope the data** — VLAN numbers are unique *per site* (the same VLAN
   number may exist on two sites), subnets may overlap *across* sites but a
   duplicate CIDR is rejected everywhere, and all listings above let you
   filter to just the new site.
3. **Check isolation** — `backend/tests/test_multisite.py` locks the
   cross-site rules in (VLAN reuse across sites, duplicate-subnet rejection,
   independent naming counters).

## Project layout

```
vf_cmdb/
├── backend/            FastAPI app, models, CRUD, routers, Alembic, seed
│   ├── app/
│   │   ├── models.py       SQLAlchemy models (all tables)
│   │   ├── crud.py         generic async CRUD + changelog + naming hook
│   │   ├── naming.py       name-generation engine
│   │   ├── registry.py     resource-slug → model map
│   │   ├── routers/        generic CRUD, special (ipam/naming/facts), ansible
│   │   ├── seed.py         idempotent data seeder
│   │   └── seed_subnets.json
│   ├── alembic/            migrations
│   ├── Containerfile · entrypoint.sh · requirements.txt
│   ├── dev-container.sh   containerized dev loop (stencil conversion needs it)
├── frontend/           React + Vite + AG Grid UI
│   ├── src/pages/          Dashboard, Sites, RackView, compute, IPAM, …
│   ├── src/components/      Layout, EntityGrid
│   ├── Containerfile · nginx.conf
├── ansible/            cmdb_inventory.py + README
├── deploy/quadlet/     systemd Quadlet units (.container/.network/.volume)
├── deploy-podman.sh    build / up / down / logs / quadlet helper
├── podman-compose.yml
├── .env.example
└── README.md
```
