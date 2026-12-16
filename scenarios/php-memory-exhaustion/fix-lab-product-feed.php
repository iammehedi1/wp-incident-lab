<?php
/**
 * Plugin Name: Lab Product Feed (synthetic)
 * Description: JSON product feed for a marketplace at /?lab-feed=1. Version 1.1.0: the fix. Lab use only.
 * Version: 1.1.0
 *
 * The fix: stream the feed. Query 200 posts at a time without meta/term caches or a found-rows
 * count, write each item as soon as it is built, and drop the runtime object cache between
 * batches. Peak memory now depends on the batch size, not the catalogue size.
 * Raising memory_limit instead would only move the cliff to the next import.
 */

add_action(
	'template_redirect',
	function () {
		if ( ! isset( $_GET['lab-feed'] ) ) {
			return;
		}
		header( 'Content-Type: application/json; charset=utf-8' );
		echo '[';
		$first = true;
		$page  = 1;
		do {
			$query = new WP_Query(
				array(
					'post_type'              => 'post',
					'post_status'            => 'publish',
					'posts_per_page'         => 200,
					'paged'                  => $page,
					'orderby'                => 'ID',
					'order'                  => 'ASC',
					'no_found_rows'          => true,
					'update_post_meta_cache' => false,
					'update_post_term_cache' => false,
				)
			);
			foreach ( $query->posts as $post ) {
				echo ( $first ? '' : ',' ) . wp_json_encode(
					array(
						'id'          => $post->ID,
						'title'       => $post->post_title,
						'url'         => get_permalink( $post ),
						'description' => wp_strip_all_tags( wpautop( $post->post_content ) ),
					)
				);
				$first = false;
			}
			$count = count( $query->posts );
			unset( $query );
			wp_cache_flush_runtime();
			++$page;
		} while ( 200 === $count );
		echo ']';
		exit;
	}
);
