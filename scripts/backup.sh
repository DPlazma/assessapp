#!/usr/bin/env bash
# Daily backup for AssessApp — database dump + media volume archive.
#
# Usage:
#   ./scripts/backup.sh              # run from repo root
#   BACKUP_RETENTION_DAYS=14 ./scripts/backup.sh
#
# Cron example (2am daily):
#   0 2 * * * /home/dplaza_da/assessapp/scripts/backup.sh >> /home/dplaza_da/assessapp/backups/backup.log 2>&1
#
# Optional off-site copy — set in .env or environment:
#   BACKUP_REMOTE=user@backup-server:/backups/assessapp

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKUP_ROOT="${BACKUP_ROOT:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
STAMP="$(date +%Y-%m-%d_%H-%M-%S)"
DEST="${BACKUP_ROOT}/${STAMP}"
LOG_PREFIX="[$(date '+%Y-%m-%d %H:%M:%S')]"

# Read select vars from .env without executing it (values may contain spaces/special chars)
_env_var() {
    local key="$1" default="$2"
    if [[ -f "${REPO_ROOT}/.env" ]]; then
        local val
        val="$(grep -E "^${key}=" "${REPO_ROOT}/.env" | tail -1 | cut -d= -f2- | tr -d '\r' | sed 's/^["'\''"]//; s/["'\''"]$//')"
        if [[ -n "${val}" ]]; then
            echo "${val}"
            return
        fi
    fi
    echo "${default}"
}

DB_CONTAINER="${BACKUP_DB_CONTAINER:-assessapp-db-1}"
POSTGRES_USER="${POSTGRES_USER:-$(_env_var POSTGRES_USER assessapp)}"
POSTGRES_DB="${POSTGRES_DB:-$(_env_var POSTGRES_DB assessapp)}"
MEDIA_VOLUME="${BACKUP_MEDIA_VOLUME:-assessapp_media_files}"
BACKUP_REMOTE="${BACKUP_REMOTE:-$(_env_var BACKUP_REMOTE "")}"

log() { echo "${LOG_PREFIX} $*"; }

mkdir -p "${DEST}"

log "Starting backup → ${DEST}"

# ── 1. PostgreSQL dump (custom format, compressed) ─────────────────
if docker ps --format '{{.Names}}' | grep -qx "${DB_CONTAINER}"; then
    log "Dumping database from ${DB_CONTAINER}…"
    docker exec "${DB_CONTAINER}" pg_dump \
        -U "${POSTGRES_USER}" \
        -Fc \
        "${POSTGRES_DB}" \
        > "${DEST}/database.dump"
    DUMP_SIZE="$(du -h "${DEST}/database.dump" | cut -f1)"
    log "Database dump complete (${DUMP_SIZE})"
else
    log "ERROR: DB container '${DB_CONTAINER}' not running — aborting"
    rm -rf "${DEST}"
    exit 1
fi

# ── 2. Media volume archive ────────────────────────────────────────
if docker volume inspect "${MEDIA_VOLUME}" >/dev/null 2>&1; then
    log "Archiving media volume ${MEDIA_VOLUME}…"
    docker run --rm \
        -v "${MEDIA_VOLUME}:/media:ro" \
        -v "${DEST}:/backup" \
        alpine:3.20 \
        tar czf /backup/media.tar.gz -C /media .
    MEDIA_SIZE="$(du -h "${DEST}/media.tar.gz" | cut -f1)"
    log "Media archive complete (${MEDIA_SIZE})"
else
    log "WARNING: Media volume '${MEDIA_VOLUME}' not found — skipping media backup"
fi

# ── 3. Manifest ────────────────────────────────────────────────────
cat > "${DEST}/manifest.txt" <<EOF
AssessApp backup
Created: $(date -Iseconds)
Host: $(hostname)
Database container: ${DB_CONTAINER}
Media volume: ${MEDIA_VOLUME}
Files:
  database.dump  — PostgreSQL custom-format dump (pg_restore)
  media.tar.gz   — Contents of the media Docker volume
Restore: see docs/BACKUP_RESTORE.md or run scripts/restore.sh
EOF

# ── 4. Retention — remove backups older than N days ────────────────
log "Pruning backups older than ${RETENTION_DAYS} days…"
find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime "+${RETENTION_DAYS}" -print -exec rm -rf {} + 2>/dev/null || true

# ── 5. Optional off-site copy ──────────────────────────────────────
if [[ -n "${BACKUP_REMOTE:-}" ]]; then
    log "Copying to remote: ${BACKUP_REMOTE}…"
    rsync -az --delete-after \
        "${DEST}/" \
        "${BACKUP_REMOTE}/${STAMP}/"
    log "Remote copy complete"
fi

TOTAL="$(du -sh "${DEST}" | cut -f1)"
log "Backup finished successfully (${TOTAL}) → ${DEST}"
