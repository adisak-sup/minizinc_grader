#!/usr/bin/env bash
# pg_dump to backups/ (keeps 14 days). Cron: 30 3 * * * /srv/grader/backup.sh daily
# Optional: BACKUP_S3=s3://bucket/prefix in .env → also copied with the instance role (aws cli in a container).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p backups && chmod 700 backups
f="backups/grader-$(date +%Y%m%d-%H%M%S)-${1:-manual}.sql.gz"
docker compose --env-file .env --env-file .deploy.env exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$f"
chmod 600 "$f"
find backups -name '*.sql.gz' -mtime +14 -delete
S3=$(grep -E '^BACKUP_S3=' .env | cut -d= -f2- || true)
if [ -n "$S3" ]; then
  docker run --rm -v "$PWD/backups:/b:ro" amazon/aws-cli:2.27.0 s3 cp "/b/$(basename "$f")" "$S3/" --only-show-errors
fi
echo "$f"
