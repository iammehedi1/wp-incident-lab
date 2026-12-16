# Changelog

## 0.3.0 (2026-12-17)

- All five scenarios are in the default `make ci` / `scripts/lab.sh ci` set and publish only when their `expect.json` passes: hung partner API, PHP memory fatal and autoload bloat join PHP-FPM pool saturation and InnoDB row lock wait.
- PHP `fastcgi.logging` is enabled in the lab's PHP config, so PHP fatals reach nginx's error log as FastCGI stderr (the base image sets it Off) as well as the FPM log.
- Plugin fixes now respawn PHP-FPM workers and validate opcache timestamps, so the fixed file and clean worker memory are used in verification.
- Autoload bloat latency expectations match the measured effect (about 30% higher median and 5.7x PHP peak memory, not 1.5x median); the 1.1x / 0.92x thresholds (a slower runner measured 40 to 48 ms, exactly 1.2x) and reasoning are in `expect.json` and the scenario comments.
- Hardening pass: parsers reject non-finite or oversized numeric fields, handle CRLF line endings, and reject impossible calendar timestamps; the analyzer skips malformed phase, k6, sample and event rows instead of raising, sorts signature first/last timestamps, and CLI input errors exit 2. `labtools report` no longer marks a summary without expectations as passing.
- The site builder renders placeholders in scenario titles and meta descriptions, links only `http`/`https` CI run URLs, escapes JSON embedded in the answer-key script, raises a build error for non-numeric formatted placeholder values, and no longer claims five incidents in the index when building a subset of scenarios.
- The `pages` job declares `contents: read`, `pages: write` and `id-token: write` again after the deploy split so `configure-pages` can read the Pages site metadata. Regression tests cover the parser, analyzer, builder and workflow fixes; 29 pytest tests pass locally.

## 0.2.0 (2026-12-16)

- Scenario library: PHP-FPM pool saturation and InnoDB row lock wait run and publish in CI; hung partner API, PHP memory fatal and autoload bloat run but are not published yet.
- k6 open-model load (baseline, incident, verify) with per-request correlation from nginx to PHP-FPM by request id.
- 14 diagnosis checks captured while each incident is live.
- `labtools`: typed analyzer with `--expect` (exit 1 on a failed expectation), `timeline` and `report` subcommands, property and golden tests.
- Incident console on Pages: strip-chart timeline, log view, runbook, numbers, raw evidence, and a "diagnose it" mode.
- Stack: nginx 1.30, PHP 8.4, MariaDB 11.8, WordPress 7.2.

## 0.1.0 (2026-12-09)

- One scenario (1-worker pool, nginx 504) and a static walkthrough.
