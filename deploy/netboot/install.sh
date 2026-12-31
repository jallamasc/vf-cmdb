#!/usr/bin/env bash
# Install (or refresh) the vf-cmdb netboot Quadlet — host side, unprivileged.
# ADR-003 §2: one rootless quadlet; no sudo, no --privileged, and NEVER
# started or manipulated by the backend container. The unit itself runs with
# Network=host — required for TFTP, because tftpd answers every transfer from a
# fresh TID port (RFC 1350) that rootless pasta forwarding cannot map; the
# justification is in deploy/quadlet/vf-cmdb-netboot.container and the README.
#
# Idempotent: rebuilds the image, re-renders the fallback script, copies the
# unit, daemon-reloads, enables and restarts the service. Safe to re-run.
#
# Usage: install.sh [--cmdb-host IP|fqdn] [--skip-assets] [--skip-build]
#   --cmdb-host   address baked into the STATIC FALLBACK iPXE script only
#                 (auto-detected on Linux if omitted). Nothing else is
#                 rendered per-host; no LAN addresses go into the image.
#   --skip-assets leave the existing cache untouched (offline re-install)
#   --skip-build  reuse the existing localhost/vf-cmdb-netboot image
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
QUADLET_SRC="${REPO_ROOT}/deploy/quadlet/vf-cmdb-netboot.container"
UNIT_DIR="${HOME}/.config/containers/systemd"
CACHE_DIR="${HOME}/vf-cmdb/netboot"
IMAGE="localhost/vf-cmdb-netboot:1.0.0"
SERVICE="vf-cmdb-netboot.service"

CMDB_HOST=""
SKIP_ASSETS=0
SKIP_BUILD=0
while [ $# -gt 0 ]; do
    case "$1" in
        --cmdb-host)  CMDB_HOST="$2"; shift 2 ;;
        --skip-assets) SKIP_ASSETS=1; shift ;;
        --skip-build) SKIP_BUILD=1; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

detect_cmdb_host() {
    if command -v ip >/dev/null; then
        ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}' | head -1
    fi
}

if [ -z "${CMDB_HOST}" ]; then
    CMDB_HOST="$(detect_cmdb_host || true)"
fi
if [ -z "${CMDB_HOST}" ]; then
    echo "ERROR: could not detect the CMDB host address; pass --cmdb-host" >&2
    exit 1
fi
echo "==> CMDB host for the static fallback script: ${CMDB_HOST}"

# 1. Build the serving image (nginx + tftp-hpa on alpine; TFTP only, no DHCP).
if [ "${SKIP_BUILD}" -eq 0 ]; then
    echo "==> podman build ${IMAGE}"
    podman build -t "${IMAGE}" -f "${SCRIPT_DIR}/Containerfile" "${SCRIPT_DIR}"
else
    echo "==> skipping image build (--skip-build)"
    podman image exists "${IMAGE}" || {
        echo "ERROR: ${IMAGE} missing; drop --skip-build" >&2; exit 1; }
fi

# 2. Asset cache: host dir under the $HOME/vf-cmdb/... convention, SEPARATE
#    from the state dir. fetch-assets.sh fails loudly if the network is down
#    but never deletes a verified cache — retry or pass --skip-assets.
mkdir -p "${CACHE_DIR}/http" "${CACHE_DIR}/tftp"
if [ "${SKIP_ASSETS}" -eq 0 ]; then
    echo "==> fetching pinned boot assets"
    bash "${SCRIPT_DIR}/fetch-assets.sh" --cache-dir "${CACHE_DIR}"
else
    echo "==> skipping asset fetch (--skip-assets)"
fi

# 3. Render the static fallback iPXE script (API-down / CMDB-host-reinstall
#    path). This is a host cache file, not an image layer — the image itself
#    carries no LAN addresses.
sed "s/__CMDB_HOST__/${CMDB_HOST}/g" \
    "${SCRIPT_DIR}/fallback.ipxe.tmpl" > "${CACHE_DIR}/http/fallback.ipxe"
echo "==> wrote ${CACHE_DIR}/http/fallback.ipxe"

# 4. Render the unit into the user Quadlet directory, exactly like the other
#    four vf-cmdb units (docs/DEPLOYMENT_MANUAL.md §9.2 — the wildcard copy
#    picks this file up too, hence no substitution inside the unit itself).
mkdir -p "${UNIT_DIR}"
cp -f "${QUADLET_SRC}" "${UNIT_DIR}/"
echo "==> installed ${UNIT_DIR}/$(basename "${QUADLET_SRC}")"

# 5. Reload the user daemon, enable and (re)start — rootless, no sudo.
systemctl --user daemon-reload
systemctl --user enable "${SERVICE}" >/dev/null
if systemctl --user is-active --quiet "${SERVICE}"; then
    echo "==> restarting ${SERVICE} to pick up the refreshed image"
    systemctl --user restart "${SERVICE}"
else
    echo "==> starting ${SERVICE}"
    systemctl --user start "${SERVICE}"
fi

# 6. Show the result.
echo
systemctl --user --no-pager -l status "${SERVICE}" || true
echo
podman ps --filter name=vf_cmdb_netboot
echo
echo "Verify:  curl http://${CMDB_HOST}:8081/fallback.ipxe"
echo "         (TFTP fallback reads come from pre-staged firmware URLs)"
