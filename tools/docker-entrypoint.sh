#!/usr/bin/env bash
# Container entrypoint.
#
# Modes (first argument, default "web"):
#   web     migrate, then gunicorn, the Celery worker, Celery beat, and
#           one delivery worker per lane (auth, transactional, bulk)
#   worker  the Celery worker, beat, and the lane workers, no web server and no migrations; for a
#           dedicated worker container from the same image
#   other   run the given command, for example: python manage.py create_service_key …
#
# SCHEDULER_ENABLED=false keeps the scheduler out of this container, and
# EMAIL_WORKERS_ENABLED=false keeps the lane workers out. The scheduler needs REDIS_URL
# (or CELERY_BROKER_URL). Production settings already refuse to start without REDIS_URL.
# See docs/scheduled-jobs.md.
#
# Supervision: every process runs as a child of this script. A SIGTERM or SIGINT is
# forwarded to all of them. If a child ignores SIGTERM, it is SIGKILLed after 30
# seconds. If one exits the others are stopped and the container exits with that
# status, so Docker or Coolify restarts it. Beat is a process of its
# own, not a child of the worker, so a Beat crash restarts the container.
set -euo pipefail

MODE="${1:-web}"
if [ "$#" -gt 0 ]; then
  shift
fi

LANES=(auth transactional bulk)

log() {
  echo "entrypoint: $*" >&2
}

# Same truthy values as config/settings.py (surrounding whitespace ignored).
is_true() {
  case "$(printf '%s' "${1:-}" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')" in
    1 | true | yes | on) return 0 ;;
    *) return 1 ;;
  esac
}

# Set and not only whitespace (settings strips it).
is_set() {
  [ -n "$(printf '%s' "${1:-}" | tr -d '[:space:]')" ]
}

broker_configured() {
  is_set "${CELERY_BROKER_URL:-}" || is_set "${REDIS_URL:-}"
}

prepare_data_dir() {
  local sqlite_file sqlite_dir
  sqlite_file="${SQLITE_PATH:-/app/data/db.sqlite3}"
  sqlite_dir="$(dirname "${sqlite_file}")"
  mkdir -p "${sqlite_dir}"
  if [ "${sqlite_dir}" = "/app/data" ] && [ -z "${POSTGRES_DATABASE_URL:-}" ]; then
    log "INFO: For persistent data when using --rm, run with a named volume: -v email-service-data:/app/data"
  fi
}

GUNICORN_ARGS=(
  gunicorn
  --bind 0.0.0.0:8000
  --workers "${GUNICORN_WORKERS:-2}"
  --threads "${GUNICORN_THREADS:-2}"
  --timeout "${GUNICORN_TIMEOUT:-120}"
  --access-logfile -
  --logger-class config.gunicorn_logging.RedactingLogger
  --error-logfile -
  config.wsgi:application
)

# One worker process with a small thread pool. Threads keep memory low: a purge run
# (up to 5 minutes) never blocks webhook retries with the default concurrency of 2.
# --quiet drops the startup banner, which prints the broker URL.
WORKER_ARGS=(
  celery -A config --quiet worker
  --pool threads
  --concurrency "${CELERY_WORKER_CONCURRENCY:-2}"
  --hostname "${OTEL_SERVICE_NAME:-email-service}@%h"
  --without-gossip
  --without-mingle
  --without-heartbeat
)

# In-memory scheduler: no shelve or dbm schedule file. On Python 3.13 and later the
# default PersistentScheduler uses dbm.sqlite3, which can crash Beat with
# "locking protocol" while the worker stays up, so the container looks healthy
# after jobs have stopped. The schedule lives in CELERY_BEAT_SCHEDULE, so a restart
# starts a fresh schedule from those job definitions.
BEAT_ARGS=(
  celery -A config --quiet beat
  --scheduler celery.beat.Scheduler
)

PIDS=()
STOP_SIGNAL=""
# Marker read by tools/healthcheck.py: worker mode has no HTTP server.
if [ -z "${WORKER_MODE_MARKER-}" ]; then
  WORKER_MODE_MARKER="/tmp/email-worker-mode"
fi


start() {
  "$@" &
  PIDS+=("$!")
}

start_scheduler() {
  if ! is_true "${SCHEDULER_ENABLED:-true}"; then
    log "SCHEDULER_ENABLED=false: scheduled jobs are not started in this container."
  elif ! broker_configured; then
    # Only reachable with DEBUG=true: production settings require REDIS_URL.
    log "WARNING: REDIS_URL is not set, so scheduled jobs (retry_webhooks, sweep_email_queue, purge_expired_data) are not running."
    log "WARNING: Set REDIS_URL to run them in this container. It is required when DEBUG is false. See docs/scheduled-jobs.md."
  else
    log "starting Celery worker"
    start "${WORKER_ARGS[@]}"
    log "starting Celery beat"
    start "${BEAT_ARGS[@]}"
  fi
}

start_lane_workers() {
  if ! is_true "${EMAIL_WORKERS_ENABLED:-true}"; then
    log "EMAIL_WORKERS_ENABLED=false: lane workers are not started in this container."
    return
  fi
  local lane
  for lane in "${LANES[@]}"; do
    log "starting the ${lane} lane worker"
    start python manage.py run_email_worker --lane "${lane}"
  done
}

stop_children() {
  local pid
  for pid in "${PIDS[@]}"; do
    kill -TERM "${pid}" 2>/dev/null || true
  done
}


# Reap children after SIGTERM. Celery beat can ignore or delay SIGTERM (for
# example a non-daemon telemetry thread), which would hang `wait` until Docker
# SIGKILLs the container (exit 137). After a 30-second grace (tasks are acked
# on receipt), SIGKILL any process that is still running so the container can
# exit 0 on a clean stop.
reap_or_kill() {
  local grace=30
  # Optional test hook (plain expansion, not a documented setting).
  # 1-4 digit positive integers only (1-9999); anything else keeps the default.
  if [[ "${STOP_GRACE_SECONDS-}" =~ ^[1-9][0-9]{0,3}$ ]]; then
    grace="${STOP_GRACE_SECONDS}"
  fi
  log "waiting up to ${grace}s for processes to stop"
  local pid still
  local deadline=$((SECONDS + grace))
  while true; do
    still=0
    for pid in "${PIDS[@]}"; do
      if kill -0 "${pid}" 2>/dev/null; then
        still=1
        break
      fi
    done
    if [ "${still}" -eq 0 ]; then
      break
    fi
    if [ "${SECONDS}" -ge "${deadline}" ]; then
      for pid in "${PIDS[@]}"; do
        if kill -0 "${pid}" 2>/dev/null; then
          log "process ${pid} did not stop, sending SIGKILL"
          kill -KILL "${pid}" 2>/dev/null || true
        fi
      done
      break
    fi
    sleep 0.2
  done
  wait "${PIDS[@]}" 2>/dev/null || true
}

on_signal() {
  STOP_SIGNAL="$1"
  log "received ${STOP_SIGNAL}, stopping"
  stop_children
}

# Run with the commands already started in PIDS: forward SIGTERM and SIGINT, and exit as
# soon as one of them exits.
supervise() {
  trap 'on_signal SIGTERM' TERM
  trap 'on_signal SIGINT' INT

  local status=0
  set +e
  # Returns when the first child exits, or early when a trapped signal arrives.
  wait -n "${PIDS[@]}"
  status=$?
  # on_signal already forwarded the signal. A second TERM can land while a child
  # is still in its own TERM handler.
  if [ -z "${STOP_SIGNAL}" ]; then
    stop_children
  fi
  reap_or_kill
  set -e
  if [ -n "${STOP_SIGNAL}" ]; then
    log "stopped"
    exit 0
  fi
  log "a process exited with status ${status}, stopping the container"
  if [ "${status}" -eq 0 ]; then
    status=1
  fi
  exit "${status}"
}

# Settings import already refuses an empty SECRET_KEY. This check refuses a
# short or placeholder key when DEBUG=false (authapi.E001).
run_production_check() {
  if ! is_true "${DEBUG:-false}"; then
    python manage.py check
  fi
}

case "${MODE}" in
  web)
    prepare_data_dir
    run_production_check
    python manage.py migrate --noinput
    start "${GUNICORN_ARGS[@]}"
    start_scheduler
    start_lane_workers
    supervise
    ;;
  worker)
    prepare_data_dir
    run_production_check
    start_scheduler
    start_lane_workers
    if [ "${#PIDS[@]}" -eq 0 ]; then
      log "ERROR: worker mode has nothing to run. Set REDIS_URL for the scheduler, or EMAIL_WORKERS_ENABLED=true."
      exit 1
    fi
    : > "${WORKER_MODE_MARKER}"
    supervise
    ;;
  *)
    prepare_data_dir
    exec "${MODE}" "$@"
    ;;
esac
