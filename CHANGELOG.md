# Changelog

## 0.2.0 (2026-12-16)

- Scenario library: PHP-FPM pool saturation and InnoDB row lock wait run and publish in CI; hung partner API, PHP memory fatal and autoload bloat run but are not published yet.
- k6 open-model load (baseline, incident, verify) with per-request correlation from nginx to PHP-FPM by request id.
- 14 diagnosis checks captured while each incident is live.
- `labtools`: typed analyzer with `--expect` (exit 1 on a failed expectation), `timeline` and `report` subcommands, property and golden tests.
- Incident console on Pages: strip-chart timeline, log view, runbook, numbers, raw evidence, and a "diagnose it" mode.
- Stack: nginx 1.30, PHP 8.4, MariaDB 11.8, WordPress 7.2.

## 0.1.0 (2026-12-09)

- One scenario (1-worker pool, nginx 504) and a static walkthrough.
