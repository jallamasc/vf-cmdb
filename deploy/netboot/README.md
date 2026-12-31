# vf-cmdb netboot serving container (ADR-003, issue #24 slice A)

Rootless Podman Quadlet that serves boot assets over **HTTP 8081** (UEFI HTTP
Boot primary) and **TFTP 8082/udp** (fallback), using `Network=host` (see
"Why host networking" below). It is a *serving* image built
from `deploy/netboot/Containerfile` (alpine + nginx + tftp-hpa); it is **not**
an upstream netboot image — see "Why self-built" below. It is **never a DHCP
server** (ADR-003 §1) and is never started or manipulated by the backend
container (§2).

## Files

| file | purpose |
|---|---|
| `../quadlet/vf-cmdb-netboot.container` | fifth Quadlet unit, shape-matched to the existing four |
| `Containerfile` | serving image (nginx + tftp-hpa on alpine) |
| `nginx.conf` | HTTP 8081 vhost, request logging, `/healthz` |
| `start.sh` | container entrypoint (tftpd + nginx foreground) |
| `fetch-assets.sh` | downloads pinned release assets into the cache, checksum-verified |
| `checksums.txt` | pinned sha256 of the assets (netboot.xyz release 3.0.3) |
| `fallback.ipxe.tmpl` | static fallback boot script, rendered by `install.sh` |
| `install.sh` | idempotent host-side installer (see below) |

## Enable

```bash
bash deploy/netboot/install.sh              # auto-detects the CMDB host address
bash deploy/netboot/install.sh --cmdb-host 192.0.2.10   # override
```

`install.sh` is idempotent and unprivileged: builds the image, fills
`~/vf-cmdb/netboot/{http,tftp}`, renders the fallback script, copies the unit
into `~/.config/containers/systemd/`, does `systemctl --user daemon-reload`,
enables and restarts the service. **No sudo, no `--privileged`.** It DOES use
host networking — justified in the next section, because TFTP on a published
port is unworkable under rootless podman, which is exactly the ADR-003 §1
situation ("TFTP on a high port" needs no root and no DHCP socket).

## Point firmware

UEFI HTTP Boot on each server is pre-staged (ADR-003 open question (b), the
recommended option (iii)) to fetch:

- primary URL: `http://<cmdb-host>:8081/netboot.xyz.efi` (locally cached copy)
- fallback URL: `http://<cmdb-host>:8081/fallback.ipxe` — for anything that
  already runs iPXE and would otherwise chain to a CMDB-rendered menu

BIOS-only NICs use `netboot.xyz-undionly.kpxe` from `tftp://<cmdb-host>:8082/`
— but TFTP needs the NIC's next-server/boot-file to point at `:8082`
deliberately (e.g. via the vendor's one-time boot-device setting); this unit
provides no DHCP to tell it so, by design.

## API-down behaviour

`fallback.ipxe` is **static** and lives in the host cache, so when the FastAPI
backend is down — or the CMDB host itself is reinstalling — a host that
reached iPXE still boots the generic cached netboot.xyz menu. It must never be
able to reach a hosted installer; that happens only for *claimed* MACs once
the per-MAC renderer exists (later slice).

## Why host networking

TFTP answers every transfer from a **new per-transfer TID port** (RFC 1350) —
verified empirically on 2026-12-30 for `tftpd-hpa`, `dnsmasq` and busybox
`tftpd` alike, and reproduced with a 6-line UDP server that mimics the TID
pattern. Rootless podman's default port forwarder (`pasta`) only maps UDP
replies that come from the published port, so a TFTP read through
`-p 8082:8082/udp` times out on every retry; slirp4netns is removed in podman
6.x, and publishing the same port twice cannot pin the TID. Binding 8082/udp
directly in the rootless host netns (`Network=host`) is the only correct
shape: no root (port > 1024), no `--privileged`, no DHCP socket, standard
TFTP behaviour. Nginx on 8081 rides along in the same netns. **This is the
one deliberate deviation from the other four Quadlets**, which use
`vf-cmdb.network` + published ports.

## Offline cache

Assets are served from `~/vf-cmdb/netboot/{http,tftp}` (separate from the
`~/vf-cmdb/state` dir — that one belongs to the backend ↔ host `.path` trust
boundary). `fetch-assets.sh` verifies each download against the pinned
`checksums.txt` **before** replacing the cached copy, so a failed download
never destroys a good offline cache. Refresh = update `checksums.txt` +
`RELEASE_TAG`, re-run `install.sh`. Slice-A limitation, stated plainly: the
*first* hop (firmware → iPXE binary) is fully local, but the generic
netboot.xyz menu that binary presents still chains to boot.netboot.xyz
online; a fully offline menu is later-slice work (local `menus.tar.gz` + a
re-pointed autoexec).

## What could NOT be verified on this dev machine

This Mac is **arm64**; the deployment hosts are **x86_64 Proxmox**. Verified
here: the Containerfile builds, the container serves HTTP 200 on 8081 and a
successful TFTP read on 8082 (against the real asset tree). **Only verifiable
on a deployment host:** booting real x86_64 UEFI firmware off the cached
`netboot.xyz.efi`, BIOS PXE behaviour of `undionly.kpxe`, TFTP blocksize/retry
quirks of actual NIC firmware, whether the estate's firmware accepts the
`:8081`/`:8082` port suffixes in boot URLs, and the amd64 build of the image
on Proxmox (built and tested here as arm64).

## Why self-built

Upstream images are unusable on this estate (verified 2026-12-30):
`ghcr.io/netbootxyz/netboot.xyz` manifest fetch error; `docker.io/linuxserver/netbootxyz`
has no arm64 manifest; `docker.io/netbootxyz/netboot.xyz` access denied. The
pinned *assets* (iPXE binaries) download fine from the GitHub release, and the
estate keeps them locally cached anyway — so a thin serving image removes both
the broken multi-arch dependency and the upstream-latency dependency.
