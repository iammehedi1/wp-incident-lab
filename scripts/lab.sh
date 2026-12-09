#!/usr/bin/env bash
# WordPress incident lab driver. Every request goes to 127.0.0.1 only.
# Usage: scripts/lab.sh up|baseline|repro|logs|fix|verify|reset|run|ci
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${LAB_PORT:-10180}"
case "$PORT" in 101[0-9][0-9]) ;; *) echo "LAB_PORT must be in 10100-10199" >&2; exit 2 ;; esac
BASE="http://127.0.0.1:${PORT}"
E="${EVIDENCE_DIR:-evidence/run-1}"
SLOW_S=3                                   # each slow request holds a worker this long
SLOW_N="${LAB_SLOW_REQUESTS:-3}"           # concurrent slow requests per burst
[ "$SLOW_N" -ge 1 ] && [ "$SLOW_N" -le 5 ] || { echo "LAB_SLOW_REQUESTS must be 1-5" >&2; exit 2; }
BUDGET_MB="${LAB_FPM_MEMORY_BUDGET_MB:-256}"
CAP=8
dc() { docker compose "$@"; }
wp() { dc run --rm -T wpcli wp "$@"; }
log() { printf '[lab] %s\n' "$*"; }
mkdir -p "$E"

# probe LABEL PATH -> one TSV row: label path status ttfb total
probe() {
  curl -s -o /dev/null --max-time 20 \
    -w "$1\t$2\t%{http_code}\t%{time_starttransfer}\t%{time_total}\n" "${BASE}$2" || true
}

wait_http() { # wait until the home page answers 200 (max ~60s)
  for _ in $(seq 1 60); do
    [ "$(curl -s -o /dev/null --max-time 5 -w '%{http_code}' "$BASE/")" = 200 ] && return 0
    sleep 1
  done
  echo "site did not return 200 in time" >&2; return 1
}

header() { printf 'label\tpath\tstatus\tttfb_s\ttotal_s\n'; }

# SLOW_N slow requests at once, then one ordinary visitor 1s later (queued behind them).
burst() {
  local out="$1" tmp; tmp="$(mktemp -d)"
  for i in $(seq 1 "$SLOW_N"); do probe "slow-$i" "/?lab-slow=${SLOW_S}" > "$tmp/$i" & done
  sleep 1
  probe visitor "/" > "$tmp/v" &
  wait
  { header; cat "$tmp"/*; } > "$out"
  rm -rf "$tmp"
  cat "$out"
}

count_status() { awk -F'\t' -v s="$2" 'NR>1 && $3==s {n++} END {print n+0}' "$1"; }

cmd_up() {
  dc up -d db php nginx
  log "waiting for the WordPress files"
  for _ in $(seq 1 60); do dc exec -T php test -f /var/www/html/wp-config.php && break; sleep 1; done
  if wp core is-installed 2>/dev/null; then
    echo "fresh_install=no" > "$E/seed.txt"
  else
    local pw; pw="$(openssl rand -hex 16)"   # never stored; the lab admin is not used
    wp core install --url="$BASE" --title="Harbor Lane Bakery (lab)" \
      --admin_user=lab-admin --admin_password="$pw" --admin_email=lab-admin@example.test --skip-email
    wp rewrite structure '/%postname%/'
    wp post create --post_status=publish --post_title="Opening hours for the winter season" \
      --post_content="Fictional post. Harbor Lane Bakery opens at 7:00 from December to February."
    wp post create --post_status=publish --post_title="Sourdough class waitlist" \
      --post_content="Fictional post. The Saturday sourdough class is full; join the waitlist at the counter."
    wp post create --post_status=publish --post_title="New rye loaf" \
      --post_content="Fictional post. A dark rye with caraway joins the bread shelf this week."
    echo "fresh_install=yes" > "$E/seed.txt"
  fi
  wp option get blogname >> "$E/seed.txt"
  wait_http
  log "site is up at $BASE (pool max_children=$(dc exec -T php printenv FPM_MAX_CHILDREN))"
}

cmd_baseline() {
  { header; probe home "/"; probe post "/new-rye-loaf/"; probe slow-alone "/?lab-slow=${SLOW_S}"; } \
    | tee "$E/baseline.tsv"
  [ "$(count_status "$E/baseline.tsv" 200)" = 3 ] || { echo "baseline is not all 200" >&2; exit 1; }
  log "baseline: 3/3 returned 200"
}

cmd_repro() {
  log "burst: ${SLOW_N} slow requests + 1 visitor against $BASE"
  burst "$E/failure.tsv"
  local n; n="$(count_status "$E/failure.tsv" 504)"
  [ "$n" -ge 1 ] || { echo "expected at least one 504, got none" >&2; exit 1; }
  log "reproduced: ${n} of $((SLOW_N + 1)) requests returned 504"
  log "waiting for the queued PHP work to drain"
  sleep $((SLOW_S * SLOW_N)); wait_http
}

cmd_logs() { # logs [tag] [since]
  local tag="${1:-failure}" since=()
  [ -n "${2:-}" ] && since=(--since "$2")
  dc logs --no-color --no-log-prefix "${since[@]}" nginx > "$E/nginx-$tag.log" 2>&1
  dc logs --no-color --no-log-prefix "${since[@]}" php > "$E/php-fpm-$tag.log" 2>&1
  grep -hE 'upstream timed out|max_children|status=504' "$E/nginx-$tag.log" "$E/php-fpm-$tag.log" \
    > "$E/decisive-$tag.log" || true
  cat "$E/decisive-$tag.log"
  if [ "$tag" = failure ]; then
    grep -q 'upstream timed out' "$E/decisive-$tag.log" || { echo "missing nginx timeout line" >&2; exit 1; }
    grep -q 'max_children' "$E/decisive-$tag.log" || { echo "missing php-fpm max_children line" >&2; exit 1; }
  fi
}

cmd_fix() {
  local rss n
  # Peak RSS (VmHWM) of the busiest pool worker after it served real WordPress requests.
  # shellcheck disable=SC2016  # expands inside the container on purpose
  rss="$(dc exec -T php sh -c 'for d in /proc/[0-9]*; do tr "\0" " " < $d/cmdline 2>/dev/null | grep -q "pool www" && awk "/^VmHWM/{print \$2}" $d/status; done' | sort -n | tail -1)"
  [ -n "$rss" ] || { echo "could not measure worker memory" >&2; exit 1; }
  n=$(( BUDGET_MB * 1024 / rss )); [ "$n" -gt "$CAP" ] && n=$CAP; [ "$n" -lt 1 ] && n=1
  printf 'worker_peak_rss_kb\t%s\nmemory_budget_mb\t%s\ncap\t%s\nmax_children_before\t%s\nmax_children_after\t%s\n' \
    "$rss" "$BUDGET_MB" "$CAP" "$(dc exec -T php printenv FPM_MAX_CHILDREN)" "$n" | tee "$E/fix.tsv"
  log "applying pm.max_children=$n (floor(${BUDGET_MB} MB / ${rss} kB), capped at $CAP)"
  FPM_MAX_CHILDREN="$n" dc up -d --no-deps php
  dc restart nginx   # re-resolve the recreated php container
  wait_http
  dc exec -T php php-fpm -tt 2>&1 | grep -E 'pm\.(max_children|start_servers|min_spare|max_spare)' \
    | sed 's/^.*NOTICE: *//' | tee "$E/fpm-config-after.txt" || true
}

cmd_verify() {
  log "same burst after the fix"
  local since; since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  burst "$E/recovery.tsv"
  local ok total=$((SLOW_N + 1)); ok="$(count_status "$E/recovery.tsv" 200)"
  cmd_logs recovery "$since" > /dev/null
  [ "$ok" = "$total" ] || { echo "recovery: only ${ok}/${total} returned 200" >&2; exit 1; }
  log "recovered: ${ok}/${total} returned 200"
}

cmd_reset() {
  dc --profile tools down -v --remove-orphans
  local left; left="$(docker volume ls -q --filter label=com.docker.compose.project=wp-incident-lab)"
  [ -z "$left" ] || { echo "volumes left after reset: $left" >&2; exit 1; }
  log "reset: containers and volumes removed"
}

cmd_run() { # one full incident cycle into $E
  cmd_up; cmd_baseline; cmd_repro; cmd_logs failure; cmd_fix; cmd_verify
  dc images > "$E/images.txt"
  cmd_reset
}

cmd_ci() { # two clean cycles; the second proves reset leaves nothing behind
  docker compose config -q
  rm -rf evidence
  EVIDENCE_DIR=evidence/run-1 "$0" run
  EVIDENCE_DIR=evidence/run-2 "$0" run
  grep -q fresh_install=yes evidence/run-2/seed.txt || { echo "run 2 was not a fresh install" >&2; exit 1; }
  python3 - <<'PY'
import json, os, time
json.dump({
  "sha": os.environ.get("GITHUB_SHA", "local"),
  "run_id": os.environ.get("GITHUB_RUN_ID", ""),
  "run_url": f'{os.environ.get("GITHUB_SERVER_URL", "")}/{os.environ.get("GITHUB_REPOSITORY", "")}/actions/runs/{os.environ.get("GITHUB_RUN_ID", "")}' if os.environ.get("GITHUB_RUN_ID") else "",
  "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
  "runner": os.environ.get("RUNNER_OS", "local"),
}, open("evidence/meta.json", "w"), indent=2)
PY
  log "CI lab passed twice; evidence in ./evidence"
}

"cmd_${1:?usage: lab.sh up|baseline|repro|logs|fix|verify|reset|run|ci}" "${@:2}"
