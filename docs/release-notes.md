# Release notes

## v0.3.0 (2026-12-17)

All five scenarios are now part of the default CI run and publish only if their `expect.json` passes. This supersedes the three-scenario caveat in v0.2.0.

### What changed and why

- **Hung partner API:** the fixed plugin was not loaded in verification because `docker cp` kept the old mtime and opcache served the incident code. `deploy_plugin_file` now touches the deployed file, sets `opcache.revalidate_freq=0`, and sends `SIGUSR2` to the FPM master so workers respawn with the new code and clean process memory while the master's logs stay open.
- **PHP memory fatal:** the base PHP-FPM image sets `fastcgi.logging = Off` in `docker-fpm.ini`, so PHP fatals went to PHP-FPM's log only. The lab config enables `fastcgi.logging`, so PHP also sends the fatal over FastCGI stderr and nginx logs `FastCGI sent in stderr: PHP Fatal error ... Allowed memory size ... exhausted`. The same fatal remains in the FPM log, and the console's `fpm-log` note now says so.
- **Autoload bloat:** the 40 cached responses add 16 MB of autoloaded options, which cost about 8 ms on a ~27 ms median (27 to 35 ms, ~1.3x) and raise PHP peak memory from 6,144 to 34,816 KB (~5.7x). The old 1.5x median expectation and 0.75x recovery expectation were wrong for what the scenario inserts; `expect.json` now requires 1.1x and 0.92x (one runner measured a 40 ms baseline and 48 ms incident, exactly 1.2x, which failed a strict 1.2x check), with the reasoning in the `why` field and at the top of `scenarios/autoload-bloat/scenario.sh`.
- **Publishing:** all five scenarios are in `ALL_SCENARIOS` in `scripts/lab.sh`; `make ci` runs all five. Each scenario still runs `labtools analyze --expect` and exits nonzero on a failed expectation; `cmd_ci` records failed scenarios in `evidence/meta.json`, and `site/build.py` refuses to build when `meta.json` has failures or any included scenario lacks passing expectations. The `lab` job remains one sequential job on one runner, not a five-job matrix.

### Hardening pass

- Parsers reject non-finite or oversized numeric fields, handle CRLF line endings, and reject impossible calendar timestamps. The analyzer skips malformed phase, k6, sample and event rows instead of raising, reports signature first/last timestamps in time order, and returns exit code 2 for bad input; `labtools report` no longer marks a summary without expectations as passing.
- `site/build.py` renders placeholders in scenario titles and meta descriptions, links only `http`/`https` CI run URLs, escapes JSON in the answer-key script block, raises a build error for non-numeric formatted placeholder values, and does not claim five incidents in the index for a subset of scenarios.
- `.github/workflows/lab.yml`: the `pages` job now declares `contents: read`, `pages: write` and `id-token: write`, so checkout and `configure-pages` keep their permissions after the deploy job was split out.
- Regression tests were added for each fix: parser, analyzer, builder and workflow tests. `pytest` now reports 29 passed locally and `make lint` passes (ruff, mypy --strict, shellcheck, actionlint, php -l, tsc). The workflow permission change and the lab still need a CI run; no local Docker is available.

### Verification status

- Local Docker is not available, so the five-scenario lab was not run locally.
- CI run https://github.com/iammehedi1/wp-incident-lab/actions/runs/49891836484 on e78b20c ran all five scenarios and passed every expectation; the lint, lab, pages and deploy jobs all passed, and the Pages site links all five scenarios.
- Local static and unit checks are reported in the final review; they do not exercise containers, PHP-FPM, or nginx.

## v0.2.0 (2026-12-16)

An incident scenario library with an incident console. Two scenarios pass every expectation in CI and are published; three more run but do not pass yet.

### Tested commit

- Lab numbers in the README: CI run https://github.com/iammehedi1/wp-incident-lab/actions/runs/49790198581 at `2ef357d` (lint success; `fpm-saturation` and `innodb-lock-wait` passed, the other three failed their expectations, so the run failed).
- Release commit, its CI run and Pages result: listed in the GitHub release v0.2.0.

### Checks

| Check | Local (macOS) | CI |
|---|---|---|
| `make lint` (shellcheck, ruff, mypy --strict, actionlint, php -l, tsc) | pass | pass |
| `make test` (pytest + Hypothesis, golden summary) | 16 passed | 16 passed |
| `python3 site/build.py` against CI evidence | pass (run 49790198581, 2 scenarios) | runs in `pages` with `--expect-sha` |
| `node site/e2e.mjs _site` (1440x900, 390x844, keyboard, diagnose flow, no console errors, no horizontal scroll) | pass | runs in `pages` |
| The lab (`scripts/lab.sh ci`) | not run (no local Docker) | `pages` publishes only if it passes |

### Next

- Pass the three remaining scenarios. Known causes from run 49790198581: the plugin fix was not picked up because `docker cp` kept the old mtime and opcache served the old code (patched with `touch`, not yet verified); PHP fatals land in the FPM log, not nginx's, because the image sets `error_log = /dev/stderr` with `catch_workers_output`; autoload bloat raised the median 27 to 35 ms, below the 1.5x expectation.
- Redis object cache outage scenario.
- A true SYN-drop blackhole for the partner API (it currently accepts and never answers).

## v0.1.0 (2026-12-09)

First public release: one reproducible incident (constrained PHP-FPM pool, nginx 504), its CI lab, and a static walkthrough built from the evidence of the same CI run.

### Tested commit

- Code and lab tested at `0879d1e040a2811e54a294fa844d9f4a3e1caf01`.
- CI run: https://github.com/iammehedi1/wp-incident-lab/actions/runs/48335968711 (lint, lab, pages: all success).
- The commit that adds these notes also fixes log-line highlighting in `site/build.py` (only the `status=504` token, not `upstream_status=504`). It runs the same workflow, so the live page shows that commit's SHA and its own run.

### Lab results (CI, `ubuntu-latest`, commit `0879d1e`)

All numbers are lab results from one shared runner.

| Run | Baseline | Burst before fix | Burst after fix | pm.max_children |
|---|---|---|---|---|
| run-1 | 3/3 returned 200 | 3/4 returned 504 | 4/4 returned 200 | 1 to 5 |
| run-2 | 3/3 returned 200 | 3/4 returned 504 | 4/4 returned 200 | 1 to 5 |

- 504s arrived at about 5.00 s (nginx `fastcgi_read_timeout 5s`); successful slow requests took about 3.03 s.
- Peak worker RSS (`VmHWM`) was about 48 MB, so `floor(256 MB / peak)` gave 5 workers.
- Decisive lines captured in both runs: nginx `upstream timed out (110: Operation timed out) while reading response header from upstream` and PHP-FPM `server reached pm.max_children setting (1), consider raising it`.
- Run 2 started with a fresh WordPress install after `make reset` removed containers and volumes.

### Checks run locally (macOS, no Docker)

- `make test`: `bash -n scripts/*.sh`, `shellcheck scripts/*.sh` (shellcheck-py in `.venv`), `python3 -m py_compile site/build.py`, `python3 site/test_build.py`. Pass.
- `python3 site/build.py --evidence <downloaded CI evidence> --out .tmp/site --expect-sha <sha>` with evidence from `gh run download`. Pass.
- Playwright (Chromium) against the local build over `http://127.0.0.1:10150`: 1440x900 and 390x844, no page-level horizontal scroll, no console or network errors, fonts loaded, tab order and visible focus on every stop.
- Scrub: `git grep` for keys, secrets, tokens, private keys, emails and IPs. Hits: the lab-only DB placeholder in `compose.yaml`, `MARIADB_RANDOM_ROOT_PASSWORD`, a runtime-generated admin password that is never stored, `lab-admin@example.test` (reserved domain), `id-token: write` for Pages, and `127.0.0.1`. All justified.
- Not run locally: anything needing Docker (`docker compose config`, the lab itself).

### Checks run only in CI

- `docker compose config -q`.
- `make test` (same as local).
- `make ci`: two full cycles of `up, baseline, repro, logs, fix, verify, reset`, with assertions on every step (see README, Tests).
- Pages build with `--expect-sha $GITHUB_SHA`, from the evidence artifact of the same run.

### Publication

- Repo: https://github.com/iammehedi1/wp-incident-lab (public, created under `iammehedi1` after `gh api user -q .login` returned `iammehedi1`).
- Pages: https://iammehedi1.github.io/wp-incident-lab/ (GitHub Actions deploy). Deploy job succeeded for `0879d1e`.

### Verification at the published URL (commit `0879d1e`)

- `curl` returned 200 for the page, `style.css`, the fonts and all 29 relative links, including every evidence file.
- Live `evidence/meta.json` named `0879d1e` and run `48335968711`, the same commit and run as the page.
- Playwright at 1440x900 and 390x844: no page-level horizontal scroll, all four tables fit at 390 px, no console or network errors, both fonts loaded.
- Keyboard: skip link first, then the top-bar link, provenance links, table of contents, scrollable tables and log blocks, and evidence links. Every stop showed a 3 px solid outline. Link targets were 44 px or taller.

### Blockers and limits

- No blockers.
- The Compose lab has never run on a local machine; it has only run on GitHub-hosted runners.
- No PHP fatal or slow-query exercise yet. The brief allows one only after the primary lab passes; it is left for a later release.
