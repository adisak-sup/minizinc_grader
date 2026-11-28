#!/usr/bin/env bash
# Deploy on the server (DESIGN 8A.2). Run from /srv/grader:
#   ./deploy.sh <tag>            images ghcr.io/$GHCR_OWNER/minizinc-grader{,-runner}:<tag>
#   ./deploy.sh local            images built on this machine (minizinc-grader:local)
#   FORCE=1 ./deploy.sh <tag>    ignore the deploy freeze
set -euo pipefail
cd "$(dirname "$0")"
TAG=${1:?usage: deploy.sh <tag>|local}
OWNER=${GHCR_OWNER:-adisak-sup}
if [ "$TAG" = local ]; then
  APP=minizinc-grader:local; RUNNER=minizinc-grader-runner:local
else
  APP=ghcr.io/$OWNER/minizinc-grader:$TAG; RUNNER=ghcr.io/$OWNER/minizinc-grader-runner:$TAG
fi
dc() { docker compose --env-file .env --env-file .deploy.env "$@"; }
touch .deploy.env

if [ "${FORCE:-0}" != 1 ] && dc ps --status running web -q | grep -q .; then
  dc exec -T web python manage.py deploy_check --hours "${FREEZE_HOURS:-6}" || { echo "deploy cancelled (use FORCE=1)"; exit 1; }
fi

if [ "$TAG" != local ]; then
  docker pull -q "$APP"; docker pull -q "$RUNNER"
fi

if dc ps --status running db -q | grep -q .; then
  ./backup.sh pre-deploy
fi

cp .deploy.env .deploy.env.prev
printf 'GRADER_IMAGE=%s\nRUNNER_IMAGE=%s\n' "$APP" "$RUNNER" > .deploy.env
dc up -d db
dc run --rm -T web sh -c "python manage.py migrate --noinput && python manage.py createcachetable"
dc up -d --remove-orphans

for i in $(seq 1 30); do
  if dc exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" 2>/dev/null; then
    echo "deployed $APP"
    # each release is ~1 GB of images on a 20 GB disk; older ones can be re-pulled for a rollback
    docker image prune -af --filter until=168h >/dev/null || true
    exit 0
  fi
  sleep 2
done
echo "health check failed — rolling back"
cp .deploy.env.prev .deploy.env
dc up -d --remove-orphans
exit 1
