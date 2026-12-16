# WordPress Incident Lab

Real WordPress outages reproduced in throwaway containers on every commit, with the evidence an engineer would collect and an incident console built from it.

[![CI](https://github.com/iammehedi1/wp-incident-lab/actions/workflows/lab.yml/badge.svg)](https://github.com/iammehedi1/wp-incident-lab/actions/workflows/lab.yml)
[![Release](https://img.shields.io/github/v/release/iammehedi1/wp-incident-lab)](https://github.com/iammehedi1/wp-incident-lab/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![Incident console for the PHP-FPM pool saturation scenario: request, FPM, InnoDB and memory lanes on one time axis](docs/screenshots/console-desktop.png)

Incident console: https://iammehedi1.github.io/wp-incident-lab/

## Why it exists

Most "WordPress is slow" write-ups show a fix without the failure. This lab runs the failure: real nginx, PHP-FPM, MariaDB and WordPress, a k6 load generator, a trigger, 14 diagnosis checks taken while the incident is live, a fix, and the same load again. Every number and log line on the console comes from the CI run of the commit it shows. The site, posts and traffic are synthetic.

## Quick start

Needs Docker with Compose v2, `make` and `python3`. Use a machine you can throw away; the lab binds `127.0.0.1:10180` only.

```sh
make scenario-fpm-saturation    # one full run, about 2 minutes; evidence in evidence/fpm-saturation/
make ci                         # every scenario, then evidence/meta.json
make lint test                  # no Docker needed
```

## Example output

From CI run [49790198581](https://github.com/iammehedi1/wp-incident-lab/actions/runs/49790198581) at commit `2ef357d` (GitHub-hosted runner, 4 CPUs):

| Scenario | Incident (5xx / requests, p95) | After the fix, same load | Fix |
|---|---|---|---|
| `fpm-saturation` | 98 / 206, 10,001 ms | 0 / 241, 2,031 ms | `pm.max_children` 3 to 9, from 54 MB peak worker RSS |
| `innodb-lock-wait` | 141 / 149, 10,004 ms | 0 / 180, 35 ms | killed the blocking export (open 49 s); export v2 reads a snapshot |

```text
$ python3 -m labtools analyze evidence/innodb-lock-wait --expect scenarios/innodb-lock-wait/expect.json
slowlog: 8 traces; innermost frames {'mysqli_query': 8}; plugins {'lab-view-counter': 8}

expectations:
  PASS phases.incident.status.504 >= 1 (actual 141): the pool fills with blocked workers and nginx answers 504
  PASS phases.incident.by_kind.home.status.504 >= 1 (actual 67): pages that never touch the locked row fail too
  PASS phases.incident.db.max_lock_waits >= 1 (actual 8): InnoDB reports transactions in LOCK WAIT
  PASS phases.verify.db.max_lock_waits == 0 (actual 0): export v2 takes no row locks
```

(Trimmed: 4 of 8 expectations shown. The three scenarios added with the library failed their expectations in that run; they are fixed in the unreleased changes and join this table on the next CI run.)

## How it works

```mermaid
flowchart LR
  k6[k6 open-model load] --> nginx --> fpm[PHP-FPM pool] --> db[(MariaDB)]
  fpm -. slowlog, access log with request id .-> logs[(lab logs)]
  nginx -. JSON access log, error log .-> logs
  samp[samplers: FPM status, InnoDB every 1 s] --> logs
  logs --> analyze[labtools analyze --expect] --> site[site/build.py] --> pages[GitHub Pages]
```

Each run: seed, baseline load, trigger, incident load with the 14 checks in the middle, fix, verify load, collect, reset, analyze. A failed expectation fails the job, and the Pages job refuses evidence from another commit or a failed scenario.

Decisions that are not obvious:

- **Open-model load.** k6 `constant-arrival-rate` keeps sending at the set rate while the site is stuck, like real visitors. A closed model would slow down with the server and hide the queue.
- **One request id end to end.** nginx `$request_id` goes to PHP-FPM as a FastCGI param and into the FPM access log, so nginx time, PHP time, queue time and peak memory are joined per request.
- **FPM status on its own listener** (`pm.status_listen`), so it still answers when every worker is busy.
- **The fix is measured.** Pool size comes from the peak RSS of a worker that served real pages; the blocker is found through `INNODB_LOCK_WAITS`, not by killing the oldest transaction.

## Scenarios and checks

| Scenario | Status | Decisive evidence |
|---|---|---|
| PHP-FPM pool saturation (504) | published | FPM status: all workers active, listen queue 74 |
| InnoDB row lock wait (504) | published | `INNODB_LOCK_WAITS`: one blocker, many waiting `UPDATE`s |
| Hung partner API (504) | published | slowlog ends in `curl_exec()` from the plugin |
| PHP memory fatal (500) | published | `Allowed memory size ... exhausted` in the nginx error log |
| Autoload bloat (TTFB) | published | 16 MB of autoloaded options; PHP peak memory 6,144 to 34,816 KB |

Checks taken mid-incident: HTTP probe, nginx error log, status codes by URI, FPM status, FPM log, slowlog, slowest and largest PHP requests, processlist, InnoDB lock waits, InnoDB transactions, slow query log, autoload size, active plugins, container CPU and memory.

## Compatibility and test matrix

| Where | What runs | Versions |
|---|---|---|
| Local (macOS) | `make lint test`, site build, Playwright e2e | Python 3.13, Node 22, Chromium (Playwright 1.65) |
| CI (`ubuntu-latest`) | lint, tests, the lab (all five scenarios), site build, e2e, Pages | nginx 1.30.9, PHP 8.4.28, MariaDB 11.8.10, WordPress 7.2, WP-CLI 2.12.0, k6 1.8.3, Docker 29.4.2, Compose 5.1.3 |

Tests: pytest with Hypothesis property tests (parsers never raise, percentiles stay in range), a golden summary on a synthetic fixture, and site-builder and workflow checks; `mypy --strict`, `ruff`, `shellcheck`, `actionlint`, `php -l`, `tsc --checkJs --strict` on the console.

## Compared with

- **A runbook or blog post**: explains the fix; this shows the failure, the evidence and the recovery under the same load.
- **Grafana or an APM**: better for a fleet in production. This lab is for learning and testing a diagnosis, with every raw file kept.
- **Chaos tools (Toxiproxy, Pumba)**: inject network faults; these scenarios inject application faults (plugin code, SQL, pool size) that hosting support sees every week.

## Limits and safety

- Timings come from a shared CI runner and move between runs. Compare status codes, queues and log lines before milliseconds.
- The slow search is `usleep()`; real slow requests also use CPU and the database.
- No local Docker was used to build this; the lab has run only in GitHub Actions.
- All five scenarios are in the default `make ci` set. Each must pass its `expect.json`; a failed expectation fails the job and the Pages build refuses to publish its evidence.

## Related tools

- [fpm-capacity-planner](https://github.com/iammehedi1/fpm-capacity-planner): PHP-FPM pool sizing from measured memory and traffic; use it to turn the saturation scenario's peak worker memory and queue data into a defensible `pm.max_children`.
- [slowlog-lens](https://github.com/iammehedi1/slowlog-lens): WordPress-aware PHP-FPM slowlog analyzer; use it on the slowlogs the scenarios collect to name the plugin behind each slow request.
- [wp-hosting-doctor](https://github.com/iammehedi1/wp-hosting-doctor): Read-only WP-CLI checks for autoload, cron, PHP and Action Scheduler; use it to inspect the lab's memory and autoload scenarios with a production-style report.
- [nginx-wp-lint](https://github.com/iammehedi1/nginx-wp-lint): WordPress-aware nginx config linter; use it to review the lab's nginx timeouts and FastCGI settings behind the 504.
- [incident-timeline](https://github.com/iammehedi1/incident-timeline): Turns logs into a UTC timeline with status updates and a postmortem; use it to write up the incident after a lab run.

## License

MIT. Fonts: Atkinson Hyperlegible Next and Mono, SIL Open Font License 1.1 (`site/fonts/OFL-*.txt`).
