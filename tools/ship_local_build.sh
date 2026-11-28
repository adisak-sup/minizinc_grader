#!/usr/bin/env bash
# Until CI/GHCR is set up: copy the source to the server, build the images there, deploy.
#   tools/ship_local_build.sh          (FORCE=1 to skip the deploy freeze)
set -euo pipefail
cd "$(dirname "$0")/.."
H=${GRADER_HOST:-grader}
SHA=$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M)
tar --exclude=.venv --exclude=db.sqlite3 --exclude=staticfiles --exclude=.env --exclude=.git -c . | ssh "$H" "
  set -e; sudo mkdir -p /srv/grader && sudo chown \$USER /srv/grader
  rm -rf /srv/grader/src && mkdir -p /srv/grader/src && tar -x -C /srv/grader/src
  cd /srv/grader/src
  docker build -q --build-arg GIT_SHA=$SHA -t minizinc-grader:local . >/dev/null
  docker build -q -t minizinc-grader-runner:local runner >/dev/null
  cp compose.yaml Caddyfile deploy/deploy.sh deploy/backup.sh /srv/grader/
  cd /srv/grader && FORCE=${FORCE:-0} ./deploy.sh local"
