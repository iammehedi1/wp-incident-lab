<?php
/**
 * Plugin Name: Lab Product Feed (synthetic)
 * Description: JSON product feed for a marketplace at /?lab-feed=1. Version 1.0.0: the incident version. Lab use only.
 * Version: 1.0.0
 *
 * The bug: it loads every post at once (numberposts => -1), builds the whole feed as one PHP
 * array, then encodes it in one go. Peak memory grows with the catalogue. It works at 300
 * products; after an import it crosses memory_limit and every feed request dies with a fatal 500.
 */

add_action(
	'template_redirect',
	function () {
		if ( ! isset( $_GET['lab-feed'] ) ) {
			return;
		}
		$posts = get_posts(
			array(
				'post_type'   => 'post',
				'post_status' => 'publish',
				'numberposts' => -1,
			)
		);
		$items = array();
		foreach ( $posts as $post ) {
			$items[] = array(
				'id'          => $post->ID,
				'title'       => $post->post_title,
				'url'         => get_permalink( $post ),
				'description' => wp_strip_all_tags( wpautop( $post->post_content ) ),
			);
		}
		wp_send_json( $items );
	}
);
