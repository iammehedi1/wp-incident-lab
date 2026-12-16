<?php
/**
 * Plugin Name: Lab Partner Rates (synthetic)
 * Description: Shows partner exchange rates in the footer of every page. Version 1.1.0: the fix. Lab use only.
 * Version: 1.1.0
 *
 * The fix, in the order it matters:
 * 1. A 2 s timeout: a page never waits longer than that for the partner.
 * 2. Cache a good answer for 5 minutes, so normal traffic makes about one call per 5 minutes.
 * 3. After a failure, back off for 60 s (negative cache), so a partner outage costs one slow
 *    request per minute instead of one per page view. The page renders without the rates.
 */

const LAB_PARTNER_RATES_KEY     = 'lab_partner_rates';
const LAB_PARTNER_RATES_BACKOFF = 'lab_partner_rates_backoff';

function lab_partner_rates_fetch() {
	$cached = get_transient( LAB_PARTNER_RATES_KEY );
	if ( false !== $cached ) {
		return $cached;
	}
	if ( get_transient( LAB_PARTNER_RATES_BACKOFF ) ) {
		return null;
	}
	$response = wp_remote_get(
		'http://rates.partner.example.test/v1/rates',
		array( 'timeout' => 2 )
	);
	if ( is_wp_error( $response ) || 200 !== wp_remote_retrieve_response_code( $response ) ) {
		set_transient( LAB_PARTNER_RATES_BACKOFF, 1, 60 );
		return null;
	}
	$rates = json_decode( wp_remote_retrieve_body( $response ), true );
	set_transient( LAB_PARTNER_RATES_KEY, $rates, 5 * MINUTE_IN_SECONDS );
	return $rates;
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
