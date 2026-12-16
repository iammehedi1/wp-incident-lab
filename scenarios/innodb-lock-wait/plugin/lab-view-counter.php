<?php
/**
 * Plugin Name: Lab View Counter (synthetic)
 * Description: Counts post views with one UPDATE per page view. Lab use only.
 * Version: 1.0.0
 *
 * Every view of a post updates the same wp_postmeta row. That is cheap until something else
 * holds a lock on the row: then each page view waits for the lock (innodb_lock_wait_timeout,
 * 50 s by default) while it holds a PHP-FPM worker.
 */

add_action(
	'template_redirect',
	function () {
		if ( ! is_singular( 'post' ) ) {
			return;
		}
		global $wpdb;
		$wpdb->query(
			$wpdb->prepare(
				"UPDATE {$wpdb->postmeta} SET meta_value = meta_value + 1 WHERE post_id = %d AND meta_key = 'lab_views'",
				get_queried_object_id()
			)
		);
	}
);
