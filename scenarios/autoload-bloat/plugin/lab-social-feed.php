<?php
/**
 * Plugin Name: Lab Social Feed (synthetic)
 * Description: Caches social feed responses in wp_options. Version 1.0.0: the incident version. Lab use only.
 * Version: 1.0.0
 *
 * The bug: it stores each cached feed response (about 400 KB) as an option with autoload = true.
 * WordPress loads every autoloaded option on every uncached request (wp_load_alloptions), so 40
 * cached responses add about 16 MB to every page view, even pages that never show the feed.
 * Since WordPress 6.6, options over 150 KB are not autoloaded by default, but an explicit
 * `true` still forces it.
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
		update_option( $name, $payload, true );
	}
}
