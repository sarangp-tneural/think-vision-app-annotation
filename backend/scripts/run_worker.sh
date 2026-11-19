#!/usr/bin/env bash
# Start the job workers (training / auto-label / video extraction). Run from anywhere; needs Redis (REDIS_URL).
#   scripts/run_worker.sh            both workers in one shell (dev)
#   scripts/run_worker.sh gpu        only the GPU worker   (one job at a time)
#   scripts/run_worker.sh media      only the media worker (also runs the periodic stale-job reconciler)
set -euo pipefail
cd "$(dirname "$0")/.."
CELERY="${CELERY:-celery}"
gpu()   { exec "$CELERY" -A celery_app worker -Q gpu   -c 1 -n gpu@%h   --loglevel="${LOGLEVEL:-info}"; }
# -B runs celery beat inside this worker: exactly ONE worker may pass it, or the reconciler runs twice.
media() { exec "$CELERY" -A celery_app worker -Q media -c 2 -n media@%h -B -s "${CELERY_BEAT_DB:-/tmp/thinkvision-celerybeat}" --loglevel="${LOGLEVEL:-info}"; }
case "${1:-both}" in
  gpu) gpu ;;
  media) media ;;
  both)
    trap 'kill 0' EXIT
    ( media ) & ( gpu ) &
    wait ;;
  *) echo "usage: $0 [gpu|media|both]" >&2; exit 2 ;;
esac
