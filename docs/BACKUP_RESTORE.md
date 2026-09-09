# AssessApp — Backup & Restore

## Overview

AssessApp stores data in two places:

| Data | Location |
|------|----------|
| Database (students, assessments, users, etc.) | Docker volume `assessapp_postgres_data` |
| Uploaded files (evidence, EHCP PDFs, photos) | Docker volume `assessapp_media_files` |

The backup script captures both into timestamped folders under `backups/`.

## Automated daily backup

### 1. Make scripts executable

```bash
chmod +x scripts/backup.sh scripts/restore.sh
```

### 2. Test a manual backup

From the repo root:

```bash
./scripts/backup.sh
```

You should see a new folder like `backups/2026-09-01_14-30-00/` containing:

- `database.dump` — PostgreSQL custom-format dump
- `media.tar.gz` — media volume archive
- `manifest.txt` — metadata

### 3. Schedule with cron

```bash
crontab -e
```

Add:

```cron
0 2 * * * /home/dplaza_da/assessapp/scripts/backup.sh >> /home/dplaza_da/assessapp/backups/backup.log 2>&1
```

### 4. Optional off-site copy

Add to `.env`:

```env
BACKUP_REMOTE=user@backup-server:/backups/assessapp
```

The backup script rsyncs each new backup to that remote path after creation.

### Configuration (environment variables)

| Variable | Default | Description |
|----------|---------|-------------|
| `BACKUP_RETENTION_DAYS` | `30` | Delete local backups older than this |
| `BACKUP_DB_CONTAINER` | `assessapp-db-1` | Postgres container name |
| `BACKUP_MEDIA_VOLUME` | `assessapp_media_files` | Media Docker volume name |
| `BACKUP_REMOTE` | _(empty)_ | Optional rsync destination |

## Restore procedure

> **Always test restores on a non-production copy first.**

### Full restore

```bash
./scripts/restore.sh backups/2026-09-01_02-00-00
```

You will be prompted to type `RESTORE` to confirm.

### Database only

```bash
./scripts/restore.sh backups/2026-09-01_02-00-00 --database-only
```

### Media only

```bash
./scripts/restore.sh backups/2026-09-01_02-00-00 --media-only
```

### After restore

1. Check web container logs: `docker logs assessapp-web-1 --tail 30`
2. Open the app and verify a known student record
3. If evidence was restored, check an uploaded file displays correctly

## Manual restore (without script)

### Database

```bash
docker stop assessapp-web-1
cat backups/TIMESTAMP/database.dump | docker exec -i assessapp-db-1 \
  pg_restore -U assessapp -d assessapp --clean --if-exists --no-owner
docker start assessapp-web-1
```

### Media

```bash
docker run --rm \
  -v assessapp_media_files:/media \
  -v $(pwd)/backups/TIMESTAMP/media.tar.gz:/backup/media.tar.gz:ro \
  alpine:3.20 sh -c "rm -rf /media/*; tar xzf /backup/media.tar.gz -C /media"
```

## Monitoring

Check backup log for failures:

```bash
tail -50 backups/backup.log
```

List recent backups:

```bash
ls -lt backups/
```

Verify latest backup size (should not be 0 bytes):

```bash
du -sh backups/*/
```

## Disaster recovery checklist

- [ ] Database dump exists and is non-zero
- [ ] Media archive exists (may be small if no uploads yet)
- [ ] Off-site copy is current (if configured)
- [ ] Restore has been tested at least once
- [ ] `.env` file is backed up separately (contains secrets — **do not** commit to git)
