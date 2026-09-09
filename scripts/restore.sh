#!/usr/bin/env bash
# Restore AssessApp from a backup created by scripts/backup.sh
#
# Usage:
#   ./scripts/restore.sh backups/2026-09-01_02-00-00
#   ./scripts/restore.sh backups/2026-09-01_02-00-00 --database-only
#   ./scripts/restore.sh backups/2026-09-01_02-00-00 --media-only
#
# WARNING: This overwrites the current database and/or media files.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

DB_CONTAINER="${BACKUP_DB_CONTAINER:-assessapp-db-1}"
WEB_CONTAINER="${BACKUP_WEB_CONTAINER:-assessapp-web-1}"
POSTGRES_USER="${POSTGRES_USER:-assessapp}"
POSTGRES_DB="${POSTGRES_DB:-assessapp}"
MEDIA_VOLUME="${BACKUP_MEDIA_VOLUME:-assessapp_media_files}"

DATABASE_ONLY=false
MEDIA_ONLY=false

usage() {
    echo "Usage: $0 <backup-directory> [--database-only | --media-only]"
    exit 1
}

[[ $# -ge 1 ]] || usage
BACKUP_DIR="$1"
shift

while [[ $# -gt 0 ]]; do
    case "$1" in
        --database-only) DATABASE_ONLY=true ;;
        --media-only) MEDIA_ONLY=true ;;
        *) echo "Unknown option: $1"; usage ;;
    esac
    shift
done

if $DATABASE_ONLY && $MEDIA_ONLY; then
    echo "Cannot use both --database-only and --media-only"
    exit 1
fi

RESTORE_DB=true
RESTORE_MEDIA=true
$DATABASE_ONLY && RESTORE_MEDIA=false
$MEDIA_ONLY && RESTORE_DB=false

[[ -d "${BACKUP_DIR}" ]] || { echo "Backup directory not found: ${BACKUP_DIR}"; exit 1; }

echo "═══════════════════════════════════════════════════════════"
echo "  AssessApp RESTORE"
echo "  Source: ${BACKUP_DIR}"
echo "  Database: $( $RESTORE_DB && echo YES || echo skip )"
echo "  Media:    $( $RESTORE_MEDIA && echo YES || echo skip )"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "This will OVERWRITE live data. Press Ctrl+C to abort."
read -r -p "Type RESTORE to continue: " CONFIRM
[[ "${CONFIRM}" == "RESTORE" ]] || { echo "Aborted."; exit 1; }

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

POSTGRES_USER="${POSTGRES_USER:-$(_env_var POSTGRES_USER assessapp)}"
POSTGRES_DB="${POSTGRES_DB:-$(_env_var POSTGRES_DB assessapp)}"

# ── Database restore ───────────────────────────────────────────────
if $RESTORE_DB; then
    DUMP="${BACKUP_DIR}/database.dump"
    [[ -f "${DUMP}" ]] || { echo "Missing ${DUMP}"; exit 1; }

    echo "Stopping web container to release DB connections…"
    docker stop "${WEB_CONTAINER}" 2>/dev/null || true

    echo "Restoring database…"
    # Drop and recreate public schema, then restore
    docker exec -i "${DB_CONTAINER}" psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" <<'SQL'
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid();
SQL

    docker exec -i "${DB_CONTAINER}" dropdb -U "${POSTGRES_USER}" --if-exists "${POSTGRES_DB}_restore_tmp" 2>/dev/null || true

    cat "${DUMP}" | docker exec -i "${DB_CONTAINER}" pg_restore \
        -U "${POSTGRES_USER}" \
        -d "${POSTGRES_DB}" \
        --clean \
        --if-exists \
        --no-owner \
        --no-acl \
        2>&1 || true

    echo "Database restore complete."
    echo "Starting web container…"
    docker start "${WEB_CONTAINER}" 2>/dev/null || true
fi

# ── Media restore ──────────────────────────────────────────────────
if $RESTORE_MEDIA; then
    ARCHIVE="${BACKUP_DIR}/media.tar.gz"
    [[ -f "${ARCHIVE}" ]] || { echo "Missing ${ARCHIVE}"; exit 1; }

    echo "Restoring media volume…"
    docker run --rm \
        -v "${MEDIA_VOLUME}:/media" \
        -v "$(realpath "${ARCHIVE}"):/backup/media.tar.gz:ro" \
        alpine:3.20 \
        sh -c "rm -rf /media/* /media/.[!.]* 2>/dev/null; tar xzf /backup/media.tar.gz -C /media"

    echo "Media restore complete."
fi

echo ""
echo "Restore finished. Verify the app:"
echo "  docker logs ${WEB_CONTAINER} --tail 20"
echo "  curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/"
