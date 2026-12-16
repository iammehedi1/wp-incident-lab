# shellcheck shell=bash disable=SC2034  # SC_* variables are read by scripts/lab.sh
# Autoload bloat: a plugin caches 40 large responses as autoloaded options. Every uncached request
# now loads about 16 MB of options before WordPress renders anything; TTFB and memory per request rise.
# On CI runners this adds about 8 ms to a 27-40 ms median (1.2x to 1.3x) and ~28 MB PHP peak memory, so
# expect.json checks 1.1x (and 0.92x back after the fix) rather than a 1.5x median that 16 MB cannot
# produce; the memory assertion (over 2x) and autoload-size assertion (over 10x) carry the incident.
SC_TITLE="Autoloaded options bloat raises TTFB"
SC_POOL=8
SC_LOAD_RATE=8
SC_LOAD_MIX='[{"path":"/","kind":"home","weight":1},{"path":"/new-rye-loaf/","kind":"post","weight":1}]'

autoload_bytes() { wp option list --autoload=on --format=total_bytes | tr -d '[:space:]'; }

sc_setup() {
  install_plugin plugin lab-social-feed
  printf 'autoload_bytes_baseline\t%s\n' "$(autoload_bytes)" > "$E/fix.tsv"
}

sc_trigger() {
  wp eval 'lab_social_feed_refresh();'
  local b; b="$(autoload_bytes)"
  printf 'autoload_bytes_incident\t%s\n' "$b" >> "$E/fix.tsv"
  event trigger "social feed refresh stores 40 responses with autoload=true (autoloaded options now $b bytes)"
}

sc_fix() {
  deploy_plugin_file fix-lab-social-feed.php lab-social-feed
  wp eval 'wp_set_options_autoload( lab_social_feed_option_names(), false );'
  local b; b="$(autoload_bytes)"
  printf 'autoload_bytes_after_fix\t%s\n' "$b" >> "$E/fix.tsv"
  event fix "deployed lab-social-feed 1.1.0 (autoload=false) and ran wp_set_options_autoload(..., false): autoloaded options now $b bytes"
}
