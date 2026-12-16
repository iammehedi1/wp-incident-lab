# shellcheck shell=bash disable=SC2034  # SC_* variables are read by scripts/lab.sh
# PHP-FPM pool saturation: a small pool, traffic with a share of slow uncached search requests,
# the listen queue grows until nginx gives up after fastcgi_read_timeout and answers 504.
SC_TITLE="PHP-FPM pool saturation (504)"
SC_POOL=3
# Baseline: 3 req/s, one in six requests is a 2 s uncached search.
SC_BASELINE_RATE=3
SC_BASELINE_MIX='[{"path":"/","kind":"home","weight":3},{"path":"/new-rye-loaf/","kind":"post","weight":2},{"path":"/?s=rye&lab-slow=2000","kind":"search","weight":1}]'
# Incident and verify: a newsletter drives 8 req/s, one in three to uncached search.
SC_LOAD_RATE=8
SC_LOAD_MIX='[{"path":"/","kind":"home","weight":1},{"path":"/new-rye-loaf/","kind":"post","weight":1},{"path":"/?s=rye&lab-slow=2000","kind":"search","weight":1}]'
FIX_BUDGET_MB="${LAB_FPM_MEMORY_BUDGET_MB:-512}"
FIX_CAP=12

sc_setup() { :; }

sc_trigger() {
  event trigger "traffic rises from 3 to 8 req/s; one in three requests is a 2 s uncached search"
}

sc_fix() {
  local rss n
  # Peak RSS (VmHWM) of the busiest pool worker after it served real WordPress requests.
  # shellcheck disable=SC2016  # expands inside the container on purpose
  rss="$(dc exec -T php sh -c 'for d in /proc/[0-9]*; do tr "\0" " " < $d/cmdline 2>/dev/null | grep -q "pool www" && awk "/^VmHWM/{print \$2}" $d/status; done' | sort -n | tail -1)"
  [ -n "$rss" ] || die "could not measure worker memory"
  n=$(( FIX_BUDGET_MB * 1024 / rss )); [ "$n" -gt "$FIX_CAP" ] && n=$FIX_CAP; [ "$n" -lt 1 ] && n=1
  printf 'worker_peak_rss_kb\t%s\nmemory_budget_mb\t%s\ncap\t%s\nmax_children_before\t%s\nmax_children_after\t%s\n' \
    "$rss" "$FIX_BUDGET_MB" "$FIX_CAP" "$FPM_MAX_CHILDREN" "$n" > "$E/fix.tsv"
  event fix "pm.max_children $FPM_MAX_CHILDREN -> $n: floor(${FIX_BUDGET_MB} MB / ${rss} kB peak worker RSS), cap $FIX_CAP"
  FPM_MAX_CHILDREN="$n" dc up -d --no-deps php
  dc restart nginx   # re-resolve the recreated php container
  wait_http
  dc exec -T php php-fpm -tt 2>&1 | grep -E 'pm\.(max_children|start_servers|min_spare_servers|max_spare_servers)' \
    | sed 's/^.*NOTICE: *//' > "$E/fpm-config-after.txt" || true
}
