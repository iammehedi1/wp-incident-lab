#!/usr/bin/env bash
# WordPress incident lab driver. Every request goes to 127.0.0.1 or the Compose network.
#
#   scripts/lab.sh run <scenario>    one full incident cycle into evidence/<scenario>/
#   scripts/lab.sh ci [scenario...]  every scenario (or the ones named) plus evidence/meta.json
#   scripts/lab.sh list              scenario names
#   scripts/lab.sh reset             remove containers and volumes
#
# A cycle: up, seed, baseline load, trigger, incident load (+ diagnosis checks mid-way),
# fix, verify under the same load, collect logs, analyze against expect.json, reset.
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${LAB_PORT:-10180}"
case "$PORT" in 101[0-9][0-9]) ;; *) echo "LAB_PORT must be in 10100-10199" >&2; exit 2 ;; esac
BASE="http://127.0.0.1:${PORT}"
EV_ROOT="${EVIDENCE_ROOT:-evidence}"
BASELINE_S="${LAB_BASELINE_S:-15}"
INCIDENT_S="${LAB_INCIDENT_S:-30}"
VERIFY_S="${LAB_VERIFY_S:-30}"
# Every scenario runs in `ci` and is published only if its expect.json passes.
ALL_SCENARIOS=(fpm-saturation innodb-lock-wait slow-external-http php-memory-exhaustion autoload-bloat)

export COMPOSE_PROFILES="${COMPOSE_PROFILES:-}"
dc() { docker compose "$@"; }
wp() { dc --progress quiet run --rm -T wpcli wp "$@"; }
# SQL as the WordPress user; the password stays inside the db container's environment.
# shellcheck disable=SC2016  # expands inside the container on purpose
dbq() { dc exec -T db sh -c 'MYSQL_PWD="$MARIADB_PASSWORD" exec mariadb -uwordpress wordpress "$@"' sh "$@"; }
log() { printf '[lab %s] %s\n' "${SC:-}" "$*"; }
die() { printf '[lab %s] FAIL: %s\n' "${SC:-}" "$*" >&2; exit 1; }
now_ms() { local t="$EPOCHREALTIME"; t="${t/[.,]/}"; echo $((10#$t / 1000)); }

# Timeline annotations: phases.tsv (phase start/end) and events.tsv (what the driver did).
mark() { printf '%s\t%s\t%s\n' "$1" "$2" "$(now_ms)" >> "$E/phases.tsv"; }
event() { printf '%s\t%s\t%s\n' "$(now_ms)" "$1" "$2" >> "$E/events.tsv"; log "$1: $2"; }

wait_http() { # until the home page answers 200 (max ~90 s)
  for _ in $(seq 1 90); do
    [ "$(curl -s -o /dev/null --max-time 5 -w '%{http_code}' "$BASE/")" = 200 ] && return 0
    sleep 1
  done
  die "site did not return 200 in time"
}

load_scenario() {
  SC="$1"
  [ -f "scenarios/$SC/scenario.sh" ] || { echo "unknown scenario: $SC (try: scripts/lab.sh list)" >&2; exit 2; }
  SC_DIR="scenarios/$SC"
  E="$EV_ROOT/$SC"
  SC_POOL=8
  SC_BASELINE_RATE=""; SC_BASELINE_MIX=""
  sc_verify_background() { :; }
  # shellcheck source=/dev/null
  . "$SC_DIR/scenario.sh"
  : "${SC_LOAD_RATE:?scenario must set SC_LOAD_RATE}" "${SC_LOAD_MIX:?scenario must set SC_LOAD_MIX}"
  export FPM_MAX_CHILDREN="$SC_POOL"
}

# ---------------------------------------------------------------- stack and seed
cmd_up() {
  dc up -d db php nginx
  log "waiting for the WordPress files"
  for _ in $(seq 1 60); do dc exec -T php test -f /var/www/html/wp-config.php && break; sleep 1; done
  local pw; pw="$(openssl rand -hex 16)"   # never stored; the lab admin is not used
  wp core install --url="$BASE" --title="Harbor Lane Bakery (lab)" \
    --admin_user=lab-admin --admin_password="$pw" --admin_email=lab-admin@example.test --skip-email
  wp rewrite structure '/%postname%/' --quiet
  wp post create --post_status=publish --post_title="Opening hours for the winter season" --post_name=winter-hours \
    --post_content="Fictional post. Harbor Lane Bakery opens at 7:00 from December to February." --porcelain
  wp post create --post_status=publish --post_title="New rye loaf" --post_name=new-rye-loaf \
    --post_content="Fictional post. A dark rye with caraway joins the bread shelf this week." --porcelain
  wait_http
  log "site is up at $BASE (pm.max_children=$FPM_MAX_CHILDREN)"
}

install_plugin() { # install_plugin <dir under scenario> <slug> : copy and activate, like a deploy
  dc exec -T php mkdir -p "/var/www/html/wp-content/plugins/$2"
  dc cp "$SC_DIR/$1/." "php:/var/www/html/wp-content/plugins/$2/"
  wp plugin activate "$2" --quiet
}

deploy_plugin_file() { # deploy_plugin_file <file under scenario> <slug> : replace the plugin's main file
  dc cp "$SC_DIR/$1" "php:/var/www/html/wp-content/plugins/$2/$2.php"
  # docker cp keeps the checkout mtime, which can equal the old file's; opcache would keep the old code.
  dc exec -T php touch "/var/www/html/wp-content/plugins/$2/$2.php"
  # Respawn the FPM workers: new workers validate the new mtime (revalidate_freq=0) and start with
  # clean process memory, while SIGUSR2 leaves the master's open log files intact.
  dc exec -T php sh -c 'kill -s USR2 1'
  sleep 3   # wait for the new workers to come up; wait_http in sc_fix's caller confirms readiness
}

# ---------------------------------------------------------------- samplers
SAMPLER_PIDS=()
start_samplers() {
  ( while :; do
      t="$(now_ms)"; s="$(curl -s --max-time 2 "$BASE/fpm-status?json" || true)"
      case "$s" in "{"*) printf '{"ts_ms":%s,"fpm":%s}\n' "$t" "$s" ;; *) printf '{"ts_ms":%s,"fpm":null}\n' "$t" ;; esac
      sleep 1
    done ) >> "$E/samples-fpm.jsonl" 2>/dev/null &
  SAMPLER_PIDS+=($!)
  ( while :; do
      r="$(dbq -N -B -e "SELECT ROUND(UNIX_TIMESTAMP(NOW(3))*1000),
        (SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE COMMAND='Query' AND ID<>CONNECTION_ID()),
        (SELECT COUNT(*) FROM information_schema.INNODB_TRX WHERE trx_state='LOCK WAIT'),
        (SELECT COALESCE(MAX(TIMESTAMPDIFF(SECOND,trx_started,NOW())),0) FROM information_schema.INNODB_TRX),
        (SELECT VARIABLE_VALUE FROM information_schema.GLOBAL_STATUS WHERE VARIABLE_NAME='THREADS_CONNECTED')" 2>/dev/null || true)"
      if [ -n "$r" ]; then
        read -r t q w a c <<< "$r"
        printf '{"ts_ms":%s,"queries":%s,"lock_waits":%s,"oldest_trx_s":%s,"connected":%s}\n' "$t" "$q" "$w" "$a" "$c"
      fi
      sleep 1
    done ) >> "$E/samples-db.jsonl" 2>/dev/null &
  SAMPLER_PIDS+=($!)
}
stop_samplers() { for p in "${SAMPLER_PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; SAMPLER_PIDS=(); }

# ---------------------------------------------------------------- load
run_load() { # run_load <phase> <rate> <seconds> <mix-json>
  mkdir -p "$E/k6"; chmod 0777 "$E/k6"   # k6 runs as an unprivileged user
  mark "$1" start
  K6_OUT="$PWD/$E/k6" dc --progress quiet run --rm -T -e PHASE="$1" -e RATE="$2" -e DURATION="$3s" -e MIX="$4" -e SITE_HOST="127.0.0.1:${PORT}" \
    k6 run --quiet --no-color /scripts/load.js
  mark "$1" end
}

# ---------------------------------------------------------------- diagnosis checks
# Every scenario runs the same checks in the middle of the incident, so the console's
# "diagnose it" mode shows what each check really returned, including the ones that find nothing.
check() { # check <id> <where> <command as shown> -- <command to run...>
  local id="$1" where="$2" shown="$3" t0 out; shift 4
  t0="$(now_ms)"
  out="$("$@" 2>&1)" || true
  { printf '# check: %s\n# where: %s\n# command: %s\n# at_ms: %s\n# took_ms: %s\n# ---\n' \
      "$id" "$where" "$shown" "$t0" "$(( $(now_ms) - t0 ))"
    if [ -n "$out" ]; then printf '%s\n' "$out"; else printf '(no output: the command returned nothing, for SQL an empty set)\n'; fi
  } > "$E/checks/$id.txt"
}
in_nginx() { dc exec -T nginx sh -c "$1"; }
in_php() { dc exec -T php sh -c "$1"; }
probe3() {
  for _ in 1 2 3; do
    curl -s -o /dev/null --max-time 12 -w 'GET / -> %{http_code}  ttfb=%{time_starttransfer}s  total=%{time_total}s\n' "$BASE/"
  done
}
fpm_status() {
  curl -s --max-time 5 "$BASE/fpm-status"
  printf -- '--- per worker (state, request duration in us, request URI) ---\n'
  curl -s --max-time 5 "$BASE/fpm-status?full" | grep -E '^(state|request duration|request URI):' | paste - - - | head -20
}
lock_waits_sql="SELECT r.trx_mysql_thread_id AS waiting_thread, TIMESTAMPDIFF(SECOND, r.trx_wait_started, NOW()) AS waiting_s,
  LEFT(r.trx_query, 70) AS waiting_query, b.trx_mysql_thread_id AS blocking_thread,
  TIMESTAMPDIFF(SECOND, b.trx_started, NOW()) AS blocking_trx_age_s, LEFT(COALESCE(b.trx_query, '(idle in transaction)'), 40) AS blocking_query
FROM information_schema.INNODB_LOCK_WAITS w
JOIN information_schema.INNODB_TRX b ON b.trx_id = w.blocking_trx_id
JOIN information_schema.INNODB_TRX r ON r.trx_id = w.requesting_trx_id
ORDER BY waiting_s DESC LIMIT 10"
autoload_sql="SELECT option_name, LENGTH(option_value) AS bytes FROM wp_options
WHERE autoload IN ('yes','on','auto-on','auto') ORDER BY bytes DESC LIMIT 6"

slowlog_tail() { # whole traces only: a plain tail starts in the middle of one
  local f=/var/log/lab/php-fpm-slow.log
  if ! dc exec -T php test -s "$f"; then echo "(slowlog is empty: no request has run longer than 1 s)"; return; fi
  dc exec -T php cat "$f" | awk '/^\[.*\]  \[pool /{n++} n{a[n]=a[n] $0 "\n"} END{for(i=(n>2?n-2:1);i<=n;i++) printf "%s\n", a[i]}'
}
innodb_transactions() { dbq -e 'SHOW ENGINE INNODB STATUS\G' | sed -n '/^TRANSACTIONS/,/^FILE I\/O/p' | head -50; }
autoload_report() {
  printf 'autoloaded bytes: '; wp option list --autoload=on --format=total_bytes
  wp db query "$autoload_sql"
}

run_checks() {
  mkdir -p "$E/checks"
  log "running diagnosis checks during the incident"
  check http-probe host "curl -w status/ttfb $BASE/ (x3)" -- probe3
  check nginx-error-log nginx "tail -n 15 /var/log/lab/nginx-error.log" -- \
    in_nginx 'tail -n 15 /var/log/lab/nginx-error.log'
  check nginx-access-status nginx "status counts and 5xx URIs in the last 300 access-log lines" -- \
    in_nginx 'echo "status counts (last 300 requests):"; tail -n 300 /var/log/lab/nginx-access.jsonl | grep -o "\"status\":[0-9]*" | sort | uniq -c | sort -rn; echo "5xx by URI:"; tail -n 300 /var/log/lab/nginx-access.jsonl | grep "\"status\":5" | grep -o "\"uri\":\"[^\"]*\"" | sort | uniq -c | sort -rn | head -5'
  check fpm-status host "curl $BASE/fpm-status ; curl '$BASE/fpm-status?full'" -- fpm_status
  check fpm-log php "tail -n 12 /var/log/lab/php-fpm.log" -- in_php 'tail -n 12 /var/log/lab/php-fpm.log'
  check fpm-slowlog php "the last 3 complete traces in /var/log/lab/php-fpm-slow.log" -- slowlog_tail
  check fpm-access-top php "slowest and largest of the last 300 PHP requests (FPM access log)" -- \
    in_php 'echo "by duration (ms):"; tail -n 300 /var/log/lab/php-fpm-access.log | sort -k5 -n -r | head -5; echo "by peak memory (KB):"; tail -n 300 /var/log/lab/php-fpm-access.log | sort -k6 -n -r | head -5'
  check mysql-processlist db "SELECT ... FROM information_schema.PROCESSLIST WHERE COMMAND <> 'Sleep'" -- \
    dbq -t -e "SELECT ID, USER, COMMAND, TIME, STATE, LEFT(INFO, 80) AS INFO FROM information_schema.PROCESSLIST WHERE COMMAND <> 'Sleep' AND ID <> CONNECTION_ID() ORDER BY TIME DESC LIMIT 15"
  check innodb-lock-waits db "INNODB_LOCK_WAITS joined to INNODB_TRX (who waits on whom)" -- \
    dbq -t -e "$lock_waits_sql"
  check innodb-status db "SHOW ENGINE INNODB STATUS (TRANSACTIONS section)" -- \
    innodb_transactions
  check mysql-slow-log db "SELECT ... FROM mysql.slow_log ORDER BY start_time DESC LIMIT 8" -- \
    dbq -t -e "SELECT start_time, query_time, lock_time, rows_examined, LEFT(sql_text, 70) AS sql_text FROM mysql.slow_log ORDER BY start_time DESC LIMIT 8"
  check wp-autoload wpcli "wp option list --autoload=on --format=total_bytes ; top autoloaded options" -- \
    autoload_report
  check wp-plugins wpcli "wp plugin list --fields=name,status,version" -- wp plugin list --fields=name,status,version
  check docker-stats host "docker stats --no-stream" -- \
    docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}'
}

# ---------------------------------------------------------------- collect, analyze, reset
collect() {
  mkdir -p "$E/logs"
  dc cp nginx:/var/log/lab/. "$E/logs/"
  dbq -B -e "SELECT start_time, query_time, lock_time, rows_sent, rows_examined, sql_text FROM mysql.slow_log ORDER BY start_time" \
    > "$E/db-slow-log.tsv" || true
  {
    printf 'nginx\t%s\n' "$(dc exec -T nginx nginx -v 2>&1 | sed 's/^nginx version: //')"
    printf 'php\t%s\n' "$(dc exec -T php php -r 'echo PHP_VERSION;')"
    printf 'php_fpm\t%s\n' "$(dc exec -T php php-fpm -v | head -1)"
    printf 'mariadb\t%s\n' "$(dbq -N -e 'SELECT VERSION()')"
    printf 'wordpress\t%s\n' "$(wp core version)"
    printf 'wp_cli\t%s\n' "$(wp cli version)"
    printf 'k6\t%s\n' "$(dc run --rm -T k6 version | head -1)"
    printf 'docker\t%s\n' "$(docker version --format '{{.Server.Version}}')"
    printf 'compose\t%s\n' "$(docker compose version --short)"
    printf 'kernel\t%s\n' "$(uname -sr)"
    printf 'runner_image\t%s %s\n' "${ImageOS:-local}" "${ImageVersion:-}"
    printf 'cpus\t%s\n' "$(nproc 2>/dev/null || sysctl -n hw.ncpu)"
  } > "$E/versions.tsv"
  dc images > "$E/images.txt"
}

cmd_reset() {
  dc --profile tools --profile partner down -v --remove-orphans
  local left; left="$(docker volume ls -q --filter label=com.docker.compose.project=wp-incident-lab)"
  [ -z "$left" ] || die "volumes left after reset: $left"
  log "reset: containers and volumes removed"
}

on_exit() { # keep whatever evidence exists when a cycle fails, for the CI artifact
  stop_samplers
  [ "$1" = 0 ] || { log "cycle failed; collecting logs for the evidence artifact"; collect > /dev/null 2>&1 || true; }
}

cmd_run() { # one full incident cycle for one scenario
  load_scenario "${1:?usage: lab.sh run <scenario>}"
  rm -rf "$E"; mkdir -p "$E"
  printf 'phase\tevent\tts_ms\n' > "$E/phases.tsv"
  printf 'ts_ms\tkind\tdetail\n' > "$E/events.tsv"
  trap 'on_exit $?' EXIT

  cmd_up
  sc_setup
  start_samplers
  event setup "scenario ready: $SC_TITLE (pm.max_children=$FPM_MAX_CHILDREN)"

  run_load baseline "${SC_BASELINE_RATE:-$SC_LOAD_RATE}" "$BASELINE_S" "${SC_BASELINE_MIX:-$SC_LOAD_MIX}"
  sc_trigger
  run_load incident "$SC_LOAD_RATE" "$INCIDENT_S" "$SC_LOAD_MIX" &
  local load_pid=$!
  sleep $((INCIDENT_S / 2 - 3))
  run_checks
  wait "$load_pid"

  sc_fix
  wait_http
  sleep 3
  sc_verify_background
  run_load verify "$SC_LOAD_RATE" "$VERIFY_S" "$SC_LOAD_MIX"
  sleep 2   # let the samplers record the quiet period after the load
  stop_samplers
  collect
  cmd_reset
  trap - EXIT
  python3 -m labtools analyze "$E" --expect "$SC_DIR/expect.json" --write "$E/summary.json"
  log "passed"
}

cmd_ci() { # every scenario; one failure does not stop the others, but fails the job
  docker compose config -q
  local scenarios=("$@") failed=()
  [ ${#scenarios[@]} -gt 0 ] || scenarios=("${ALL_SCENARIOS[@]}")
  rm -rf "$EV_ROOT"; mkdir -p "$EV_ROOT"
  for s in "${scenarios[@]}"; do
    if ! "$0" run "$s"; then
      failed+=("$s")
      "$0" reset || true
    fi
  done
  python3 - "${scenarios[*]}" "${failed[*]:-}" <<'PY'
import json, os, sys, time
env = os.environ.get
run_url = f'{env("GITHUB_SERVER_URL", "")}/{env("GITHUB_REPOSITORY", "")}/actions/runs/{env("GITHUB_RUN_ID", "")}'
json.dump({
  "sha": env("GITHUB_SHA", "local"),
  "run_id": env("GITHUB_RUN_ID", ""),
  "run_attempt": env("GITHUB_RUN_ATTEMPT", ""),
  "run_url": run_url if env("GITHUB_RUN_ID") else "",
  "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
  "runner": f'{env("RUNNER_OS", "local")} {env("ImageOS", "")} {env("ImageVersion", "")}'.strip(),
  "scenarios": sys.argv[1].split(),
  "failed": sys.argv[2].split(),
}, open(os.path.join(env("EVIDENCE_ROOT", "evidence"), "meta.json"), "w"), indent=2)
PY
  [ ${#failed[@]} -eq 0 ] || die "failed scenarios: ${failed[*]}"
  log "all scenarios passed; evidence in ./$EV_ROOT"
}

cmd_list() { printf '%s\n' "${ALL_SCENARIOS[@]}"; }

"cmd_${1:?usage: lab.sh run <scenario> | ci [scenario...] | list | reset}" "${@:2}"
