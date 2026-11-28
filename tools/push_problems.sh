#!/usr/bin/env bash
# Import a course folder that contains grader.yaml into the server (problems arrive as drafts).
#   tools/push_problems.sh ../69_2/week01/workshop
set -euo pipefail
DIR=${1:?folder with grader.yaml}
[ -f "$DIR/grader.yaml" ] || { echo "no grader.yaml in $DIR"; exit 1; }
tar -C "$DIR" -c . | ssh "${GRADER_HOST:-grader}" \
  'cd /srv/grader && docker compose --env-file .env --env-file .deploy.env exec -T web python manage.py import_problems -'
