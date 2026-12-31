# Ansible — repeatable remote deployment

`site.yml` provisions and deploys the entire CMDB onto a VM from your workstation,
with no agent on the target. It is idempotent: re-running converges to the same
state, and it's the fast path to rebuild a lost server.

## Prerequisites (on your workstation)
```bash
sudo apt-get install -y ansible            # or: pipx install ansible
ansible-galaxy collection install -r requirements.yml
```
Plus: SSH access to the target as a sudo-capable user (key-based), and the target
running Ubuntu 22.04/24.04.

## Configure
```bash
cp inventory.example.ini inventory.ini
$EDITOR inventory.ini        # set ansible_host, ansible_user, key path
```

## Deploy
```bash
ansible-playbook -i inventory.ini site.yml
# pin the UI origin instead of "*":
ansible-playbook -i inventory.ini site.yml -e "cors_origins=http://192.168.1.50:8080"
```

## Rebuild a lost server and restore data in one shot
```bash
# copy your off-site backup archive to the new VM first, then:
ansible-playbook -i inventory.ini site.yml \
  -e restore_archive=/home/vfadmin/vf-cmdb-backup-YYYYMMDD-HHMMSS.tar.gz
```

## What it does
1. Installs Podman + tooling, enables lingering
2. Clones/updates the repo at `~/vf-cmdb` (master)
3. Templates `.env` (generates a strong DB password on first run)
4. Deploys via Quadlet (Podman ≥ 4) or compose (Podman 3.x)
5. Installs & enables the auto-update + backup timers
6. Configures the ufw firewall (SSH, 8080, 8000, 5050)
7. Optionally restores a backup archive (`-e restore_archive=...`)

## Provision a NEW host (issue #24, slice C — `provision-site.yml`)

This is a different flow from `site.yml`: it finishes a freshly-netbooted
Ubuntu host (hostname, network, base packages) and registers it back into the
CMDB. It is idempotent — a second run makes no writes.

### How a run is triggered
1. The host boots via the unattended netboot path (ADR-003: UEFI HTTP Boot →
   iPXE → installer) with `deploy/cloud-init/user-data-provision.yaml` as the
   seed; that file's placeholders name the CMDB field each value comes from.
2. From the operator's workstation (or Semaphore, later slices):
   ```bash
   ansible-playbook -i inventory.ini provision-site.yml \
     -e cmdb_hostname=pargf01 -e provision_ip=192.168.1.50 \
     -e provision_prefix=24 -e provision_gateway=192.168.1.1
   ```
3. The CMDB hostname is the naming rule's output for the device type
   (`vf_short_name`; preview read-only via `GET /api/v1/naming/generate`).

### Inventory / extra variables
| Variable | Meaning | CMDB source |
|---|---|---|
| `cmdb_hostname` | hostname to set (skipped when empty) | `vf_short_name` (naming rule) |
| `provision_ip` | static IP (all three or none → netplan untouched) | `IpAssignment.ipv4_address` |
| `provision_prefix` | prefix length | assignment's subnet `network_cidr` |
| `provision_gateway` | default gateway | `SubnetIpv4.gateway` |
| `provision_interface` | optional, auto-detected when empty | device-specific |
| `provision_timezone` | default `UTC` | `Site.timezone` |
| `cmdb_api_url` | default `http://localhost:8000/api/v1` | — |
| `cmdb_device_type` | `physical-servers` / `virtual-machines` / `network-devices` / `workstations` / `containers-apps` | `special.py:FACT_TABLES` |
| `cmdb_site_id` | optional, stamped on a created record | `Site.id` |

Registration uses ONLY existing endpoints: generic CRUD
(`GET/POST/PUT /{resource}`) and `POST /devices/{type}/{id}/facts`
(`routers/special.py:ingest_facts`, which merges the payload into the record's
`ansible_facts` JSONB). Generic entities would use
`POST /generic-entities/{id}/facts` instead. No credentials are stored in this
repo or the CMDB — they live in Semaphore (ADR-003 §trust model).

### Known gaps (slice B not built yet)
- There are no provision-run tables/endpoints in the backend yet, so run
  completion is marked inside `ansible_facts.provisioning_status: complete`
  rather than a dedicated provision-run record.
- Windows/wimboot targets are deferred per ADR-003 open question (c) — this
  slice covers Ubuntu only.

## Notes
- Rootless Podman + `systemctl --user` over SSH needs a user session bus. The
  playbook sets `XDG_RUNTIME_DIR`; if you hit D-Bus errors, ensure lingering is on
  (`loginctl enable-linger <user>`) and re-run — it's safe to repeat.
- For true systemd/Quadlet always-on, target Ubuntu 24.04 (Podman 4.9) or install
  a newer Podman on 22.04.
