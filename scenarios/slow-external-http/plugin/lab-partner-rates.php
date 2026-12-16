<?php
/**
 * Plugin Name: Lab Partner Rates (synthetic)
 * Description: Shows partner exchange rates in the footer of every page. Version 1.0.0: the incident version. Lab use only.
 * Version: 1.0.0
 *
 * The bug: it calls the partner API on every page view, without a cache, with a 15 s timeout
 * ("the partner is sometimes slow"). When the partner hangs, every page holds a PHP-FPM worker
 * for 15 s, longer than nginx waits.
 */

function lab_partner_rates_fetch() {
	$response = wp_remote_get(
		'http://rates.partner.example.test/v1/rates',
		array( 'timeout' => 15 )
	);
	if ( is_wp_error( $response ) || 200 !== wp_remote_retrieve_response_code( $response ) ) {
		return null;
	}
	return json_decode( wp_remote_retrieve_body( $response ), true );
}

add_action(
	'wp_footer',
	function () {
		$rates = lab_partner_rates_fetch();
		if ( $rates && isset( $rates['rates']['USD'] ) ) {
			printf( '<p class="lab-rates">1 EUR = %s USD</p>', esc_html( $rates['rates']['USD'] ) );
		}
	}
);
