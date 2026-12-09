<?php
/**
 * Plugin Name: Lab slow endpoint (synthetic)
 * Description: Simulates a slow, uncached plugin call for the incident lab. Lab use only.
 *
 * Any front-end request with ?lab-slow=N holds its PHP-FPM worker for N seconds (capped at 8).
 */

if ( isset( $_GET['lab-slow'] ) ) {
	$lab_slow_seconds = max( 0, min( 8, (int) $_GET['lab-slow'] ) );
	header( 'X-Lab-Slow: ' . $lab_slow_seconds );
	sleep( $lab_slow_seconds );
}
