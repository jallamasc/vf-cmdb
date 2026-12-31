#!/bin/sh
# Container entrypoint: TFTP fallback listener + nginx in the foreground.
# TFTP ONLY — this image is never a DHCP server (ADR-003 §1).
#
# NOTE on the TFTP port: the quadlet uses Network=host (justified in the unit
# file — TFTP's per-transfer-TID replies cannot traverse pasta's published
# ports), so in.tftpd simply binds 8082/udp in the host netns. Do NOT try to
# publish 8082:8082/udp on a bridge network: the RFC 1350 transfer TID means
# replies come from an ephemeral port and pasta drops them (verified 2026-12-30).
set -eu

# -L: listen without detaching; -a <addr:port>: the high port from ADR-003.
in.tftpd -L -a 0.0.0.0:8082 -s /srv/tftp -v &

exec nginx -g 'daemon off;'
