# shellcheck shell=bash disable=SC2034  # SC_* variables are read by scripts/lab.sh
# PHP memory exhaustion: a feed plugin builds the whole catalogue in memory. After an import the
# feed crosses memory_limit (128M) and every feed request ends in a PHP fatal error and a 500.
SC_TITLE="Product feed exhausts PHP memory_limit (500)"
SC_POOL=8
SC_LOAD_RATE=6
SC_LOAD_MIX='[{"path":"/","kind":"home","weight":4},{"path":"/catalogue-item-1/","kind":"post","weight":4},{"path":"/?lab-feed=1","kind":"feed","weight":1}]'
CATALOGUE_START=300
CATALOGUE_AFTER_IMPORT="${LAB_CATALOGUE_AFTER_IMPORT:-8000}"

seed_catalogue() { # seed_catalogue <from> <to> : synthetic 8 KB products, one INSERT ... SELECT
  dbq -e "INSERT INTO wp_posts (post_author, post_date, post_date_gmt, post_content, post_title, post_excerpt,
      post_status, post_name, to_ping, pinged, post_modified, post_modified_gmt, post_content_filtered, guid, post_type)
    SELECT 1, NOW(), UTC_TIMESTAMP(),
      CONCAT('<p>', REPEAT('Fictional catalogue text for a synthetic lab product. ', 150), '</p>\n\n<p>Item ', seq, '.</p>'),
      CONCAT('Catalogue item ', seq), '', 'publish', CONCAT('catalogue-item-', seq), '', '', NOW(), UTC_TIMESTAMP(), '', '', 'post'
    FROM seq_$1_to_$2"
}

sc_setup() {
  seed_catalogue 1 "$CATALOGUE_START"
  install_plugin plugin lab-product-feed
}

sc_trigger() {
  seed_catalogue $((CATALOGUE_START + 1)) "$CATALOGUE_AFTER_IMPORT"
  printf 'catalogue_before\t%s\ncatalogue_after_import\t%s\nmemory_limit\t%s\n' "$CATALOGUE_START" "$CATALOGUE_AFTER_IMPORT" \
    "$(dc exec -T php php -r 'echo ini_get("memory_limit");')" > "$E/fix.tsv"
  event trigger "catalogue import: $CATALOGUE_START -> $CATALOGUE_AFTER_IMPORT products (synthetic 8 KB posts)"
}

sc_fix() {
  deploy_plugin_file fix-lab-product-feed.php lab-product-feed
  event fix "deployed lab-product-feed 1.1.0: streams the feed in batches of 200; memory_limit unchanged"
}
