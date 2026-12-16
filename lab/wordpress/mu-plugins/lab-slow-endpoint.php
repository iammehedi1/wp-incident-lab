<?php
/**
 * Plugin Name: Lab slow endpoint (synthetic)
 * Description: Simulates a slow, uncached search backend for the fpm-saturation scenario. Lab use only.
 *
 * A front-end request with ?lab-slow=MS holds its PHP-FPM worker for MS milliseconds (capped at 8000).
 * It waits rather than computes, like a worker blocked on a remote search or database call.
 */

if ( isset( $_GET['lab-slow'] ) ) {
	$lab_slow_ms = max( 0, min( 8000, (int) $_GET['lab-slow'] ) );
	header( 'X-Lab-Slow-Ms: ' . $lab_slow_ms );
	usleep( $lab_slow_ms * 1000 );
}
