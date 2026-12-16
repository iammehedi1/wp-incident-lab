# shellcheck shell=bash disable=SC2034  # SC_* variables are read by scripts/lab.sh
# InnoDB lock wait: a long export transaction holds a row lock on a hot view-counter row; every
# post view waits on the lock while holding a PHP-FPM worker; the pool fills and the whole site 504s.
SC_TITLE="InnoDB row lock wait fills the PHP pool (504)"
SC_POOL=8
SC_LOAD_RATE=6
SC_LOAD_MIX='[{"path":"/","kind":"home","weight":1},{"path":"/new-rye-loaf/","kind":"post","weight":1}]'
EXPORT_PID=""

run_sql_file_bg() { # run_sql_file_bg <file> : a separate client session, like a cron job
  # shellcheck disable=SC2016  # expands inside the container on purpose
  dc exec -T db sh -c 'MYSQL_PWD="$MARIADB_PASSWORD" exec mariadb -uwordpress wordpress' < "$SC_DIR/$1" > /dev/null 2>&1 &
  EXPORT_PID=$!
}

sc_setup() {
  install_plugin plugin lab-view-counter
  local id; id="$(wp post list --name=new-rye-loaf --post_type=post --field=ID)"
  wp post meta add "$id" lab_views 0 --quiet
}

sc_trigger() {
  run_sql_file_bg export-v1-locking.sql
  sleep 1
  event trigger "stats export v1 starts: SELECT ... FOR UPDATE on the lab_views rows inside one long transaction"
}

sc_fix() {
  local tid age
  # The blocker is the transaction others wait on (INNODB_LOCK_WAITS), not just the oldest one.
  read -r tid age <<< "$(dbq -N -B -e "SELECT b.trx_mysql_thread_id, TIMESTAMPDIFF(SECOND, b.trx_started, NOW())
    FROM information_schema.INNODB_LOCK_WAITS w JOIN information_schema.INNODB_TRX b ON b.trx_id = w.blocking_trx_id
    ORDER BY b.trx_started LIMIT 1")"
  [ -n "$tid" ] || die "no blocking transaction found"
  dbq -e "KILL $tid"
  wait "$EXPORT_PID" 2>/dev/null || true   # the export client exits once its connection is killed
  printf 'blocking_thread\t%s\nblocking_trx_age_s\t%s\n' "$tid" "$age" > "$E/fix.tsv"
  event mitigate "KILL $tid: the blocking export transaction (open ${age} s) rolls back and releases its locks"
  event fix "stats export v2 reads from a consistent snapshot (no FOR UPDATE); it runs again during verification"
}

sc_verify_background() {
  run_sql_file_bg export-v2-snapshot.sql
  event note "stats export v2 running during verification (25 s read-only transaction)"
}
