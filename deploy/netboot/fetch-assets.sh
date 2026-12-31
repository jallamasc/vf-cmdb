#!/usr/bin/env bash
# Download the pinned boot assets into the host netboot cache (ADR-003 §2).
# Runs on the HOST, unprivileged, no sudo. Verifies each file against the
# pinned checksums in this directory BEFORE replacing the cached copy, so a
# failed/tampered download never breaks an already-good offline cache.
#
# Usage: fetch-assets.sh [--cache-dir DIR]
#   default cache dir: ${HOME}/vf-cmdb/netboot  (separate from the state dir)
set -euo pipefail

RELEASE_TAG="3.0.3"
BASE_URL="https://github.com/netbootxyz/netboot.xyz/releases/download/${RELEASE_TAG}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKSUMS="${SCRIPT_DIR}/checksums.txt"
CACHE_DIR="${HOME}/vf-cmdb/netboot"

while [ $# -gt 0 ]; do
    case "$1" in
        --cache-dir) CACHE_DIR="$2"; shift 2 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

HTTP_DIR="${CACHE_DIR}/http"
TFTP_DIR="${CACHE_DIR}/tftp"
mkdir -p "${HTTP_DIR}" "${TFTP_DIR}"

if ! command -v curl >/dev/null; then
    echo "ERROR: curl not found" >&2; exit 1
fi
# sha256sum on Linux (deployment hosts); shasum as the macOS fallback.
sha256_of() {
    if command -v sha256sum >/dev/null; then sha256sum "$1" | awk '{print $1}'
    else shasum -a 256 "$1" | awk '{print $1}' ; fi
}

expected() { awk -v f="$1" '$2 ~ f {print $1}' "${CHECKSUMS}"; }

# fetch <release-file-name> <destination-dir>
fetch() {
    local name="$1" dir="$2"
    local exp want tmp
    exp="$(expected "${name}")"
    if [ -z "${exp}" ]; then
        echo "ERROR: no pinned checksum for ${name} in ${CHECKSUMS}" >&2; exit 1
    fi
    echo "==> ${name}"
    tmp="${dir}/.${name}.part"
    curl -fSL --retry 3 --max-time 600 -o "${tmp}" "${BASE_URL}/${name}"
    want="$(sha256_of "${tmp}")"
    if [ "${want}" != "${exp}" ]; then
        echo "ERROR: ${name} sha256 ${want} != pinned ${exp}; keeping old copy" >&2
        rm -f "${tmp}"; exit 1
    fi
    mv "${tmp}" "${dir}/${name}"
}

fetch netboot.xyz.efi          "${HTTP_DIR}"
fetch netboot.xyz.efi          "${TFTP_DIR}"   # UEFI firmware may TFTP-fetch the efi too
fetch netboot.xyz-undionly.kpxe "${TFTP_DIR}"  # BIOS PXE fallback

echo "OK: cache at ${CACHE_DIR} matches deploy/netboot/checksums.txt (${RELEASE_TAG})"
