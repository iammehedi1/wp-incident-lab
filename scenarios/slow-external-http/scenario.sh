# shellcheck shell=bash disable=SC2034  # SC_* variables are read by scripts/lab.sh
# Slow external HTTP call: a plugin calls a partner API on every page with a 15 s timeout and no
# cache. The partner hangs; every page holds a worker past nginx's timeout; the site answers 504.
SC_TITLE="Hung partner API holds PHP workers (504)"
SC_POOL=8
SC_LOAD_RATE=6
SC_LOAD_MIX='[{"path":"/","kind":"home","weight":1},{"path":"/new-rye-loaf/","kind":"post","weight":1}]'

sc_setup() {
  PARTNER_MODE=ok dc --profile partner up -d partner-api
  install_plugin plugin lab-partner-rates
}

sc_trigger() {
  PARTNER_MODE=hang dc --profile partner up -d partner-api
  event trigger "partner API rates.partner.example.test accepts connections and stops answering"
}

sc_fix() {
  # deploy_plugin_file touches the file and respawns FPM workers, so opcache cannot keep serving
  # the incident 15 s timeout during verification.
  deploy_plugin_file fix-lab-partner-rates.php lab-partner-rates
  event fix "deployed lab-partner-rates 1.1.0: 2 s timeout, 5 min cache, 60 s back-off after a failure"
  event note "the partner API is still hung during verification"
}
