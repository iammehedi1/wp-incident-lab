<?php
/**
 * Plugin Name: Lab Social Feed (synthetic)
 * Description: Caches social feed responses in wp_options. Version 1.1.0: the fix. Lab use only.
 * Version: 1.1.0
 *
 * The fix: cache responses with autoload = false, so they are read only by the code that shows
 * the feed. The existing rows are switched with wp_set_options_autoload() during the deploy.
 */

function lab_social_feed_option_names() {
	$names = array();
	for ( $i = 1; $i <= 40; $i++ ) {
		$names[] = 'lab_social_cache_' . $i;
	}
	return $names;
}

function lab_social_feed_refresh() {
	foreach ( lab_social_feed_option_names() as $name ) {
		$payload = array(
			'fetched_at' => time(),
			'items'      => array_fill( 0, 400, str_repeat( 'Fictional social post text. ', 36 ) ),
		);
		update_option( $name, $payload, false );
	}
}
