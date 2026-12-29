#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Virtualfactor IT CMDB — Backup script
#
# Creates a single timestamped, self-contained backup archive containing:
#   * PostgreSQL logical dump (pg_dump custom format, compressed)
#   * The active .env file (secrets / configuration)
#   * The pgAdmin data volume (saved servers / preferences)
#   * A manifest with metadata (git commit, image digests, timestamp)
#
# Backups are written to $BACKUP_DIR (default ~/vf-cmdb-backups) and old
# archives beyond $RETENTION_DAYS are pruned automatically.
#
# Usage:
#   ./vf-cmdb-backup.sh                # normal backup
#   BACKUP_DIR=/mnt/nas/cmdb ./vf-cmdb-backup.sh
#   RETENTION_DAYS=30 ./vf-cmdb-backup.sh
#
# Designed to be run by hand OR from the vf-cmdb-backup.timer systemd unit.
# ---------------------------------------------------------------------------
set -euo pipefail

# --- Configuration ---------------------------------------------------------
REPO_DIR="${REPO_DIR:-$HOME/vf-cmdb}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/vf-cmdb-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
RETENTION_COUNT="${RETENTION_COUNT:-10}"
STATE_DIR="${STATE_DIR:-$HOME/vf-cmdb/state}"
DB_CONTAINER="${DB_CONTAINER:-vf_cmdb_db}"
PGADMIN_VOLUME="${PGADMIN_VOLUME:-vf-cmdb_pgadmin}"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
WORK="$(mktemp -d)"
STAGE="$WORK/vf-cmdb-backup-$TIMESTAMP"
ARCHIVE="$BACKUP_DIR/vf-cmdb-backup-$TIMESTAMP.tar.gz"

log() { echo "[backup $(date +%H:%M:%S)] $*"; }
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

# --- Load environment ------------------------------------------------------
if [[ -f "$REPO_DIR/.env" ]]; then
    # shellcheck disable=SC1091
    set -a; source "$REPO_DIR/.env"; set +a
fi
POSTGRES_USER="${POSTGRES_USER:-vfcmdb}"
POSTGRES_DB="${POSTGRES_DB:-vfcmdb}"

mkdir -p "$STAGE" "$BACKUP_DIR" "$STATE_DIR"

# --- Write status artifact -------------------------------------------------
write_status() {
    local state="$1" message="$2" archive_path="$3" verified="$4"
    local size=0
    if [[ -n "$archive_path" && -f "$archive_path" ]]; then
        size=$(stat -f%z "$archive_path" 2>/dev/null || stat -c%s "$archive_path" 2>/dev/null || echo 0)
    fi
    # Use jq if available, else simple JSON (camelCase keys)
    if command -v jq >/dev/null 2>&1; then
        jq -n \
            --arg state "$state" \
            --arg message "$message" \
            --arg timestamp "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" \
            --arg archive "$archive_path" \
            --argjson size "$size" \
            --argjson verified "$verified" \
            '{
                state: $state,
                message: $message,
                timestamp: $timestamp,
                archive: $archive,
                size: $size,
                verified: $verified
            }' > "$STATE_DIR/last-backup.json.tmp" && \
            mv "$STATE_DIR/last-backup.json.tmp" "$STATE_DIR/last-backup.json"
        chmod 600 "$STATE_DIR/last-backup.json" 2>/dev/null || true
    else
        cat > "$STATE_DIR/last-backup.json.tmp" <<EOF
{
  "state": "$state",
  "message": "$message",
  "timestamp": "$(date -u +"%Y-%m-%dT%H:%M:%SZ")",
  "archive": "$archive_path",
  "size": $size,
  "verified": $verified
}
EOF
        mv "$STATE_DIR/last-backup.json.tmp" "$STATE_DIR/last-backup.json"
        chmod 600 "$STATE_DIR/last-backup.json" 2>/dev/null || true
    fi
    log "Status written to $STATE_DIR/last-backup.json"
}

verify_failed() {
    log "ERROR: $1"
    log "Backup verification FAILED — removing incomplete archive."
    rm -f "$ARCHIVE" 2>/dev/null || true
    write_status "failed" "$1" "" 0
    exit 1
}

# --- 1. Database dump (custom format = compressed + selective restore) -----
log "Dumping database '$POSTGRES_DB' from container '$DB_CONTAINER'..."
# `grep -x` (NOT `-q`): with `set -o pipefail`, `grep -q` exits at the first match and
# SIGPIPEs `podman ps` mid-write, so the pipeline reports failure and this check would
# wrongly abort a perfectly healthy backup on a busy host.
if ! podman ps --format '{{.Names}}' | grep -x "$DB_CONTAINER" > /dev/null; then
    log "ERROR: database container '$DB_CONTAINER' is not running. Aborting."
    exit 1
fi
podman exec "$DB_CONTAINER" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc \
    > "$STAGE/database.dump"
log "  -> $(du -h "$STAGE/database.dump" | cut -f1) written"

# --- 2. Plain SQL dump too (human-readable, portable fallback) -------------
podman exec "$DB_CONTAINER" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    | gzip > "$STAGE/database.sql.gz"

# --- Integrity verification ------------------------------------------------
# custom format verification (non-empty + pg_restore --list)
if [[ ! -s "$STAGE/database.dump" ]]; then
    verify_failed "Custom dump is empty or missing."
fi
if ! podman exec -i "$DB_CONTAINER" pg_restore --list -U "$POSTGRES_USER" < "$STAGE/database.dump" >/dev/null 2>&1; then
    verify_failed "Custom dump failed pg_restore --list (corrupt)."
fi

# plain SQL gzip verification (non-empty + gzip -t)
if [[ ! -s "$STAGE/database.sql.gz" ]]; then
    verify_failed "Plain SQL dump is empty or missing."
fi
if ! gzip -t "$STAGE/database.sql.gz" 2>/dev/null; then
    verify_failed "Plain SQL dump failed gzip -t (corrupt)."
fi

log "Verification passed: both dumps are valid."

# --- 3. Configuration ------------------------------------------------------
[[ -f "$REPO_DIR/.env" ]] && cp "$REPO_DIR/.env" "$STAGE/.env"

# --- 4. pgAdmin volume (optional, best-effort) -----------------------------
if podman volume exists "$PGADMIN_VOLUME" 2>/dev/null; then
    log "Archiving pgAdmin volume '$PGADMIN_VOLUME'..."
    podman volume export "$PGADMIN_VOLUME" | gzip > "$STAGE/pgadmin-volume.tar.gz" || \
        log "  (pgAdmin volume export skipped)"
fi

# --- 5. Manifest -----------------------------------------------------------
{
    echo "backup_timestamp: $TIMESTAMP"
    echo "hostname: $(hostname)"
    echo "repo_dir: $REPO_DIR"
    echo "postgres_db: $POSTGRES_DB"
    echo "postgres_user: $POSTGRES_USER"
    if git -C "$REPO_DIR" rev-parse --short HEAD >/dev/null 2>&1; then
        echo "git_commit: $(git -C "$REPO_DIR" rev-parse HEAD)"
        echo "git_branch: $(git -C "$REPO_DIR" rev-parse --abbrev-ref HEAD)"
    fi
    echo "backend_image: $(podman inspect --format '{{.Id}}' localhost/vf_cmdb_backend:latest 2>/dev/null || echo n/a)"
    echo "frontend_image: $(podman inspect --format '{{.Id}}' localhost/vf_cmdb_frontend:latest 2>/dev/null || echo n/a)"
} > "$STAGE/MANIFEST.txt"

# --- 6. Package ------------------------------------------------------------
log "Packaging archive..."
tar -czf "$ARCHIVE" -C "$WORK" "vf-cmdb-backup-$TIMESTAMP"
chmod 600 "$ARCHIVE"
log "Backup complete: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

write_status "succeeded" "Backup completed successfully" "$ARCHIVE" true

# --- 7. Retention ----------------------------------------------------------
log "Pruning backups older than $RETENTION_DAYS days..."
find "$BACKUP_DIR" -maxdepth 1 -name 'vf-cmdb-backup-*.tar.gz' -type f \
    -mtime +"$RETENTION_DAYS" -print -delete || true

log "Keeping newest $RETENTION_COUNT backups..."
# List backups by modification time, newest first, skip first RETENTION_COUNT, delete rest
ls -1t "$BACKUP_DIR"/vf-cmdb-backup-*.tar.gz 2>/dev/null | \
    tail -n +$((RETENTION_COUNT + 1)) | \
    while read -r old; do
        log "  pruning $old (exceeds count limit)"
        rm -f "$old"
    done

# --- 8. Report latest ------------------------------------------------------
log "Current backups:"
ls -1t "$BACKUP_DIR"/vf-cmdb-backup-*.tar.gz 2>/dev/null | head -n 10 | sed 's/^/  /'
